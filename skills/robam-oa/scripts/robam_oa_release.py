#!/usr/bin/env python3
"""ROBAM OA installer/updater. Standard library only; never opens OA or uploads invoices."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
import zipfile

SKILL_ID = "robam-oa"
DEFAULT_MANIFEST = "https://aiwork.myroki.com/skill/robam-oa-agent/manifest.json"
MAX_DOWNLOAD = 50 * 1024 * 1024
MAX_UNPACKED = 200 * 1024 * 1024
PRESERVE = ("config.json", "config", "user", "local", ".robam-oa", "context")
REQUIRED_FILES = (
    "SKILL.md", "skill.json", "dependencies.json", "agents/openai.yaml",
    "references/expense-form.md", "references/reimbursement-form.md",
    "references/meeting-form.md", "references/training-form.md",
    "scripts/extract_invoice_data.py", "scripts/robam_oa_release.py",
    "capabilities.json", "VERSION_CONTEXT.md",
)


class ReleaseError(Exception):
    pass


class IncompleteInstallError(ReleaseError):
    def __init__(self, missing_files, version=None):
        self.missing_files = missing_files
        self.version = version
        super().__init__("技能内容不完整，缺少必要普通文件：" + "、".join(missing_files))


def validate_required_files(skill_dir, version=None):
    root = Path(skill_dir)
    missing = []
    for relative in REQUIRED_FILES:
        path = root / relative
        if (not path.is_file() or path.is_symlink()
                or any(parent.is_symlink() for parent in path.parents if parent != root and root in parent.parents)):
            missing.append(relative)
    if missing:
        raise IncompleteInstallError(missing, version)


def version_tuple(version):
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ReleaseError("版本必须为三段整数，例如 1.0.0")
    return tuple(int(x) for x in version.split("."))


def read_json(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream)


def _is_local_url(url):
    parsed = urlparse(str(url))
    # A drive letter is a local Windows path, not a URL scheme.
    return not parsed.scheme or bool(PureWindowsPath(str(url)).drive)


def fetch_bytes(location, max_bytes=MAX_DOWNLOAD):
    location = str(location)
    if _is_local_url(location):
        path = Path(location)
        if path.stat().st_size > max_bytes:
            raise ReleaseError("文件超过大小限制")
        return path.read_bytes()
    parsed = urlparse(location)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ReleaseError("远程更新仅接受 HTTPS 地址，不接受内嵌凭据")
    req = Request(location, headers={"User-Agent": "ROBAM OA-Skill-Updater/1"})
    with urlopen(req, timeout=30) as response:
        final = urlparse(response.geturl())
        if (final.scheme, final.hostname, final.port) != ("https", parsed.hostname, parsed.port):
            raise ReleaseError("更新重定向必须保持 HTTPS 和原主机")
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ReleaseError("下载超过大小限制")
    return data


def load_manifest(location=DEFAULT_MANIFEST, check_python=True):
    try:
        manifest = json.loads(fetch_bytes(location, 1024 * 1024))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ReleaseError("发布清单不是有效 JSON") from exc
    if not isinstance(manifest, dict):
        raise ReleaseError("发布清单必须为 JSON 对象")
    if manifest.get("id") != SKILL_ID:
        raise ReleaseError("发布清单的 skill ID 不匹配")
    version_tuple(manifest.get("version"))
    package = manifest.get("package", {})
    if not isinstance(package, dict):
        raise ReleaseError("发布清单的 package 必须为对象")
    if not re.fullmatch(r"[0-9a-f]{64}", package.get("sha256", "")):
        raise ReleaseError("发布清单缺少有效 SHA256")
    if not isinstance(package.get("url"), str) or not package["url"]:
        raise ReleaseError("发布清单缺少下载地址")
    minimum = manifest.get("min_python", "3.10")
    try:
        minimum_parts = tuple(int(x) for x in minimum.split("."))
    except (ValueError, AttributeError) as exc:
        raise ReleaseError("Python 最低版本格式无效") from exc
    if check_python and sys.version_info[:len(minimum_parts)] < minimum_parts:
        raise ReleaseError("此版本要求 Python " + minimum + " 或以上")
    return manifest


def resolve_package(manifest_location, package_url):
    if _is_local_url(str(manifest_location)):
        if _is_local_url(package_url):
            return str((Path(manifest_location).resolve().parent / package_url).resolve())
        raise ReleaseError("本地发布清单只允许本地安装包")
    resolved = urljoin(str(manifest_location), package_url)
    a, b = urlparse(str(manifest_location)), urlparse(resolved)
    if (a.scheme, a.hostname, a.port) != (b.scheme, b.hostname, b.port):
        raise ReleaseError("安装包必须与发布清单同源")
    return resolved


def safe_unpack(blob, directory):
    """Reject paths unsafe on either Windows or macOS before writing any file."""
    directory = Path(directory)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        infos = archive.infolist()
        if len(infos) > 5000 or sum(info.file_size for info in infos) > MAX_UNPACKED:
            raise ReleaseError("压缩包内容超过限制")
        names = set()
        for info in infos:
            name = info.filename
            parts = PurePosixPath(name).parts
            mode = (info.external_attr >> 16) & 0xFFFF
            if (not parts or name.startswith(("/", "\\")) or "\\" in name
                    or PureWindowsPath(name).drive or any(p in (".", "..") for p in name.split("/"))
                    or any(":" in p or p.endswith((".", " ")) for p in parts)
                    or any(ord(c) < 32 for c in name)
                    or parts[0] != SKILL_ID or len(parts) < 2):
                # The single top directory entry is harmless but unnecessary.
                if name == SKILL_ID + "/" and info.is_dir():
                    continue
                raise ReleaseError("压缩包含不安全路径：" + name)
            if any(p.casefold().split(".")[0] in {
                    "con", "prn", "aux", "nul", *["com" + str(n) for n in range(1, 10)],
                    *["lpt" + str(n) for n in range(1, 10)]} for p in parts):
                raise ReleaseError("压缩包含 Windows 保留文件名：" + name)
            if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                raise ReleaseError("压缩包不允许符号链接或特殊文件")
            folded = name.rstrip("/").casefold()
            if folded in names:
                raise ReleaseError("压缩包含重复路径：" + name)
            names.add(folded)
            if len(parts) > 1 and parts[1].casefold() in {p.casefold() for p in PRESERVE}:
                raise ReleaseError("安装包不得覆盖本地配置目录")
        for info in infos:
            if info.filename == SKILL_ID + "/":
                continue
            target = directory.joinpath(*PurePosixPath(info.filename).parts)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    return directory / SKILL_ID


def resolve_agent(agent):
    if agent in ("codex", "workbuddy"):
        return agent
    hints = []
    if any(os.environ.get(key) for key in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_CURRENT_THREAD_ID")):
        hints.append("codex")
    if any(os.environ.get(key) for key in ("WORKBUDDY_SESSION_ID", "WORKBUDDY_THREAD_ID", "WORKBUDDY_AGENT_ID")):
        hints.append("workbuddy")
    if len(hints) != 1:
        raise ReleaseError("无法唯一识别当前 Agent；由当前 Agent 根据宿主上下文传 --agent codex 或 workbuddy，不凭已安装目录猜测宿主")
    return hints[0]


def default_install_dir(agent):
    agent = resolve_agent(agent)
    if agent == "codex":
        if os.environ.get("CODEX_HOME"):
            return Path(os.environ["CODEX_HOME"]).expanduser() / "skills" / SKILL_ID
        candidates = [Path.home() / ".agents/skills" / SKILL_ID, Path.home() / ".codex/skills" / SKILL_ID]
        installed = [p for p in candidates if (p / "skill.json").is_file()]
        if len(installed) > 1:
            raise ReleaseError("两个 Codex 技能目录都已安装 ROBAM OA；由 Agent 指定当前启用的 --install-dir，避免更新错误副本")
        if installed:
            return installed[0]
        for candidate in candidates:
            if candidate.parent.is_dir():
                return candidate
        return Path.home() / ".codex/skills" / SKILL_ID
    known_root = os.environ.get("WORKBUDDY_SKILLS_DIR")
    if known_root:
        return Path(known_root).expanduser() / SKILL_ID
    existing = Path.home() / ".workbuddy/skills"
    if existing.is_dir():
        return existing / SKILL_ID
    raise ReleaseError("WorkBuddy 启用的技能目录未知；由 Agent 根据本机设置传 --install-dir，或使用已明确配置的 WORKBUDDY_SKILLS_DIR，不猜测未知目录")


def target_access(target):
    target = Path(target).expanduser().absolute()
    ancestor = target if target.exists() else target.parent
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    readable = ancestor.is_dir() and os.access(str(ancestor), os.R_OK | os.X_OK)
    writable = ancestor.is_dir() and os.access(str(ancestor), os.W_OK | os.X_OK)
    invalid = None
    if target.name != SKILL_ID:
        invalid = "安装目标必须以 robam-oa 结尾"
    elif target.is_symlink():
        invalid = "安装目标不能是符号链接"
    elif target.exists() and not target.is_dir():
        invalid = "安装目标不是目录"
    return {"path": str(target), "exists": target.exists(), "nearest_existing_directory": str(ancestor),
            "readable": readable, "writable": writable, "valid": invalid is None, "reason": invalid,
            "check_method": "只读 os.access 检查；未创建目录或试写文件"}


def doctor(manifest_location=DEFAULT_MANIFEST, agent="auto", install_dir=None):
    """Read-only host/dependency/version diagnosis; no mkdir, lock, download of code or writes."""
    result = {"status": "checking", "agent": None, "installed": None, "current_version": None,
              "latest_version": None, "update_available": None, "ready_to_install": False,
              "python": {"current": ".".join(str(n) for n in sys.version_info[:3]), "required": ">=3.10",
                         "satisfied": sys.version_info[:2] >= (3, 10)},
              "network": {"status": "not-checked", "manifest": str(manifest_location)}, "install_target": None,
              "missing_dependencies": [],
              "browser": {"status": "agent-check-required",
                          "requirement": "由当前 Agent 核实可读取并操作 OA 网页的浏览器能力；安装器不会自动连接 OA"},
              "optional_dependencies": [{"name": "pdfplumber", "when": "本地 PDF 发票文字提取",
                                         "installation": "按需使用宿主已有 PDF 工具或隔离 Python 环境；不执行全局 pip"}]}
    if not result["python"]["satisfied"]:
        result["missing_dependencies"].append("Python >=3.10；由用户安装或选择现有合适解释器，不自动安装系统 Python")
    try:
        result["agent"] = resolve_agent(agent)
    except ReleaseError as exc:
        result.update(status="needs-agent-context", message=str(exc))
        return result
    try:
        target = Path(install_dir).expanduser() if install_dir is not None else default_install_dir(result["agent"])
        result["install_target"] = target_access(target)
        if not result["install_target"]["valid"]:
            raise ReleaseError(result["install_target"]["reason"])
        current = installed_version(target)
        result["installed"] = current is not None
        result["current_version"] = current
        if target.exists() and current is None and any(target.iterdir()):
            raise ReleaseError("目标非空且不是 ROBAM OA 安装目录，不覆盖无关文件")
    except IncompleteInstallError as exc:
        result.update(status="incomplete-install", installed=False, current_version=exc.version,
                      missing_files=exc.missing_files, message=str(exc))
        return result
    except (ReleaseError, OSError, ValueError) as exc:
        result.update(status="needs-install-path", message=str(exc))
        return result
    if not result["install_target"]["readable"] or not result["install_target"]["writable"]:
        result["missing_dependencies"].append("技能目标目录需要当前 Agent 可读写；按宿主权限机制授权，不自动提升权限")
    try:
        manifest = load_manifest(manifest_location, check_python=False)
        result["network"]["status"] = "local-manifest" if _is_local_url(str(manifest_location)) else "available"
        result["latest_version"] = manifest["version"]
        minimum = tuple(int(n) for n in manifest.get("min_python", "3.10").split("."))
        required = max((3, 10), minimum)
        result["python"]["required"] = ">=" + ".".join(str(n) for n in required)
        result["python"]["satisfied"] = sys.version_info[:len(required)] >= required
        if not result["python"]["satisfied"] and not any(item.startswith("Python") for item in result["missing_dependencies"]):
            result["missing_dependencies"].append("Python " + result["python"]["required"])
        result["update_available"] = current is not None and version_tuple(manifest["version"]) > version_tuple(current)
    except (ReleaseError, OSError, ValueError) as exc:
        result["network"].update(status="unavailable", message=str(exc))
        result["missing_dependencies"].append("需可访问发布清单的 HTTPS 网络及有效 CA 信任链；不关闭证书校验")
    if result["missing_dependencies"]:
        result["status"] = "missing-dependencies"
    elif not result["installed"]:
        result.update(status="ready", ready_to_install=True)
    elif result["update_available"]:
        result["status"] = "update-available"
    elif version_tuple(current) > version_tuple(result["latest_version"]):
        result["status"] = "installed-newer"
    else:
        result["status"] = "up-to-date"
    return result


def bootstrap(manifest_location=DEFAULT_MANIFEST, agent="auto", install_dir=None):
    diagnosis = doctor(manifest_location, agent, install_dir)
    if diagnosis["ready_to_install"]:
        result = install_release(manifest_location, diagnosis["install_target"]["path"])
        result["doctor"] = diagnosis
        return result
    if diagnosis["status"] in ("up-to-date", "installed-newer"):
        return {"status": "noop", "version": diagnosis["current_version"], "doctor": diagnosis}
    if diagnosis["status"] == "update-available":
        return {"status": "update-available", "current_version": diagnosis["current_version"],
                "latest_version": diagnosis["latest_version"], "update_available": True,
                "message": "当前已安装较早版本；本次仅报告，用户要求更新时执行 update", "doctor": diagnosis}
    return {"status": diagnosis["status"], "message": diagnosis.get("message", "缺少必要条件，未更改本地安装"),
            "doctor": diagnosis}


def installed_version(skill_dir):
    metadata = Path(skill_dir) / "skill.json"
    if not metadata.exists():
        root = Path(skill_dir)
        if (root / "SKILL.md").exists() or (root / ".robam-oa/install-state.json").exists():
            raise IncompleteInstallError(["skill.json"])
        return None
    document = read_json(metadata)
    if not isinstance(document, dict):
        raise ReleaseError("本地 skill.json 必须为对象")
    if document.get("id") != SKILL_ID:
        raise ReleaseError("目标目录已包含其他 skill")
    version_tuple(document.get("version"))
    validate_required_files(skill_dir, document["version"])
    return document["version"]


def make_context(manifest, previous=None):
    lines = ["# ROBAM OA 本地版本上下文", "", "当前版本：" + manifest["version"],
             "发布日期：" + manifest.get("released_at", "未提供"),
             "上次安装版本：" + (previous or "首次安装"), "", "## 当前能力", ""]
    for item in manifest.get("capabilities", []):
        lines.append("- {name}：自 {since}（{date}）支持".format(
            name=item.get("name", item.get("id", "")), since=item.get("since", manifest["version"]),
            date=item.get("date", item.get("released_at", manifest.get("released_at", "")))))
    lines.extend(["", "## 本次变更", ""])
    lines.extend("- " + str(item) for item in manifest.get("changes", []))
    lines.extend(["", "安装、更新或用户查询版本时读取此上下文；正常办单按业务指引执行。",
                  "此文件是本地可读取的上下文记录，不保证不同平台自动共享聊天记忆。", ""])
    return "\n".join(lines)


def _record_context(candidate, manifest, previous):
    state_dir = candidate / ".robam-oa"
    state_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat()
    event = {"version": manifest["version"], "previous": previous, "installed_at": stamp,
             "released_at": manifest.get("released_at"), "capabilities": manifest.get("capabilities", []),
             "changes": manifest.get("changes", [])}
    (state_dir / "install-state.json").write_text(json.dumps(event, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (state_dir / "versions.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    (candidate / "VERSION_CONTEXT.md").write_text(make_context(manifest, previous), encoding="utf-8")


def _copy_preserved(old, candidate):
    for name in PRESERVE:
        source = old / name
        target = candidate / name
        if source.is_symlink():
            raise ReleaseError("保留配置路径不得是符号链接：" + str(source))
        if source.is_dir():
            if any(p.is_symlink() for p in source.rglob("*")):
                raise ReleaseError("本地配置含符号链接，请将配置移到技能目录外")
            shutil.copytree(source, target, dirs_exist_ok=True)
        elif source.is_file():
            shutil.copy2(source, target)


def install_release(manifest_location, install_dir, *, allow_same=False):
    manifest = load_manifest(manifest_location)
    target = Path(install_dir).expanduser().absolute()
    if target.name != SKILL_ID:
        raise ReleaseError("--install-dir 必须指向名为 robam-oa 的技能目录")
    if target.is_symlink():
        raise ReleaseError("安装目录不得是符号链接")
    previous = installed_version(target)
    if target.exists() and previous is None and any(target.iterdir()):
        raise ReleaseError("目标目录非空且不是已安装 ROBAM OA skill")
    if previous and version_tuple(manifest["version"]) < version_tuple(previous):
        raise ReleaseError("拒绝降级；需回滚时使用上一次备份")
    if previous == manifest["version"] and not allow_same:
        return {"status": "up-to-date", "version": previous, "install_dir": str(target)}
    data = fetch_bytes(resolve_package(manifest_location, manifest["package"]["url"]))
    if hashlib.sha256(data).hexdigest() != manifest["package"]["sha256"]:
        raise ReleaseError("SHA256 校验失败，未更改本地 skill")
    if "bytes" in manifest["package"] and len(data) != manifest["package"]["bytes"]:
        raise ReleaseError("安装包长度不匹配")
    # Validate the archive and its metadata in the system temp area first. Invalid
    # packages must not even create the selected installation parent directory.
    with tempfile.TemporaryDirectory(prefix="robam-oa-verify-") as verification:
        verified = safe_unpack(data, verification)
        validate_required_files(verified, manifest["version"])
        if installed_version(verified) != manifest["version"]:
            raise ReleaseError("安装包版本与发布清单不一致")
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = target.parent / ("." + SKILL_ID + ".install.lock")
        try:
            descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise ReleaseError("已有安装/更新锁；确认没有运行中的更新后再手动移除 " + str(lock)) from exc
        backup = None
        try:
            with os.fdopen(descriptor, "w") as stream:
                stream.write(str(os.getpid()))
            if target.is_symlink() or installed_version(target) != previous:
                raise ReleaseError("目标安装在下载期间发生变化，请重新检查更新")
            if target.exists() and previous is None and any(target.iterdir()):
                raise ReleaseError("目标目录在下载期间出现无关文件，未覆盖")
            with tempfile.TemporaryDirectory(prefix=".robam-oa-stage-", dir=target.parent) as stage:
                candidate = Path(stage) / SKILL_ID
                shutil.copytree(verified, candidate)
                if target.exists():
                    _copy_preserved(target, candidate)
                _record_context(candidate, manifest, previous)
                if target.exists():
                    backup = target.parent / ("." + SKILL_ID + ".backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
                    target.rename(backup)
                try:
                    candidate.rename(target)
                except BaseException:
                    if backup and backup.exists():
                        backup.rename(target)
                    raise
        finally:
            with contextlib.suppress(FileNotFoundError):
                lock.unlink()
    return {"status": "installed" if previous is None else "updated", "version": manifest["version"],
            "previous": previous, "install_dir": str(target), "backup": str(backup) if backup else None,
            "context_file": str(target / "VERSION_CONTEXT.md"), "capabilities": manifest.get("capabilities", []),
            "changes": manifest.get("changes", [])}


def local_capabilities(skill_dir):
    path = Path(skill_dir) / "capabilities.json"
    if path.exists():
        return read_json(path)
    state = Path(skill_dir) / ".robam-oa" / "install-state.json"
    if state.is_file():
        record = read_json(state)
        return {"version": installed_version(skill_dir), "capabilities": record.get("capabilities", []),
                "changes": record.get("changes", [])}
    return {"version": installed_version(skill_dir), "capabilities": [],
            "message": "未提供能力清单；请读取当前 SKILL.md"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="ROBAM OA skill 安装、检查更新、更新和版本能力")
    commands = parser.add_subparsers(dest="command")
    inferred = Path(__file__).resolve().parents[1]
    for name in ("install", "update", "check-update"):
        sub = commands.add_parser(name)
        sub.add_argument("--manifest", default=DEFAULT_MANIFEST)
        sub.add_argument("--install-dir", "--skill-dir", dest="install_dir", type=Path)
        sub.add_argument("--agent", choices=("codex", "workbuddy", "auto"), default="auto")
        if name == "install":
            sub.add_argument("--force-same", action="store_true", help="同版本重新安装，保留配置")
    for name in ("doctor", "bootstrap"):
        sub = commands.add_parser(name)
        sub.add_argument("--manifest", default=DEFAULT_MANIFEST)
        sub.add_argument("--install-dir", "--skill-dir", dest="install_dir", type=Path)
        sub.add_argument("--agent", choices=("codex", "workbuddy", "auto"), default="auto")
    sub = commands.add_parser("capabilities")
    sub.add_argument("--skill-dir", type=Path, default=inferred)
    sub = commands.add_parser("context")
    sub.add_argument("--skill-dir", type=Path, default=inferred)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.error("请指定 doctor、bootstrap、update 或其他子命令")
    try:
        if args.command in ("install", "update") and sys.version_info[:2] < (3, 10):
            raise ReleaseError("此技能要求 Python >=3.10；请选择已有合适解释器或请用户安装，不自动安装系统 Python")
        if args.command == "doctor":
            result = doctor(args.manifest, args.agent, args.install_dir)
        elif args.command == "bootstrap":
            result = bootstrap(args.manifest, args.agent, args.install_dir)
        elif args.command == "capabilities":
            result = local_capabilities(args.skill_dir)
        elif args.command == "context":
            path = args.skill_dir / "VERSION_CONTEXT.md"
            result = {"version": installed_version(args.skill_dir), "context_file": str(path),
                      "context": path.read_text(encoding="utf-8") if path.exists() else "首次安装前暂无本地上下文；请读取 capabilities.json"}
        elif args.command == "check-update":
            target = args.install_dir or (inferred if (inferred / "skill.json").exists() else default_install_dir(args.agent))
            manifest = load_manifest(args.manifest)
            current = installed_version(target)
            result = {"current_version": current, "latest_version": manifest["version"],
                      "update_available": current is None or version_tuple(manifest["version"]) > version_tuple(current),
                      "released_at": manifest.get("released_at"), "changes": manifest.get("changes", []),
                      "capabilities": manifest.get("capabilities", [])}
        else:
            target = args.install_dir or (inferred if args.command == "update" and (inferred / "skill.json").exists() else default_install_dir(args.agent))
            result = install_release(args.manifest, target, allow_same=getattr(args, "force_same", False))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "bootstrap" and result.get("status") in ("missing-dependencies", "needs-agent-context", "needs-install-path", "incomplete-install"):
            return 1
        return 0
    except (ReleaseError, OSError, ValueError, zipfile.BadZipFile) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
