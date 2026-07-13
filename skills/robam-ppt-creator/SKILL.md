---
name: robam-ppt-creator
description: "Create polished, presentation-ready PowerPoint decks through a three-stage ROBAM PPT workflow: first collect requirements and produce a reviewed page-by-page outline, then generate three visual style collage options with imagegen, then expand the chosen style into high-resolution slide visuals and build the final PPT. Use this skill whenever the user wants to create, beautify, redesign, or generate a high-quality PPT, especially when they mention PPT大纲, 逐页内容, 视觉建议, 风格拼图, imagegen美化PPT, 可编辑PPT, or 商业汇报PPT. Do not skip the outline review and style-selection checkpoints unless the user explicitly asks to."
---

# ROBAM PPT Creator

Use this skill to help users create beautiful, structured, business-ready PPT decks. The workflow is deliberately staged because good PPT output depends on aligning content logic before visual production.

The skill has three checkpoints:

1. Create and review the PPT outline.
2. Generate three distinct visual style collage options.
3. Expand the selected style into slide visuals and produce the final PPT.

Do not rush into PowerPoint generation. A polished PPT starts with a clean story, then a visual direction, then production.

## Default Language

Use Chinese by default unless the user requests another language. Keep wording concise, practical, and presentation-facing.

## Required Companion Skills

When the task reaches visual generation, first check whether an `imagegen` skill is available in the current session's available skills list.

- If `imagegen` is available, use that skill through the normal skill mechanism and read its `SKILL.md` before generating images.
- Do not reference a machine-specific skill path such as `/Users/.../imagegen/SKILL.md` in user-facing prompts or reusable instructions.
- If `imagegen` is not available, tell the user that visual collage generation needs an image generation skill, then ask whether to continue with a text-only visual direction, install/enable an image generation skill, or create the PPT directly with the `presentations` skill.

When the task reaches final PPT creation, use the `presentations` skill if available. Read its `SKILL.md` before building or editing a PPTX.

If either skill is unavailable, explain the limitation and continue with the closest useful fallback.

## Stage 1: Create The Outline

Trigger this stage when the user asks to create a PPT, redesign a PPT, generate a deck, or start from a topic.

Before writing the outline, collect the minimum required brief. Extract anything already present in the conversation first, then ask only for missing information.

### Requirement Brief

Collect:

- PPT topic or working title
- Purpose: sharing, training, business report, proposal, review, product launch, project plan, etc.
- Audience: executives, product, R&D, sales, clients, cross-functional team, new joiners, etc.
- Desired page count or speaking duration
- Desired style: tech, clean business, warm illustrated, premium dark, product demo, training course, etc.
- Core message the audience should remember
- Existing materials: text, screenshots, data, brand assets, reference PPTs, images, links
- Narrative structure if the user already has one
- Must-include sections and must-avoid content
- Output preference: only outline now, visual drafts next, final editable PPTX, or image-backed PPT

If the user has already supplied enough information, do not over-interview. Move directly into the outline.

### Outline Output Format

For Stage 1, output only the outline and wait for user review. Use this exact intent:

```text
帮我生成ppt的大纲和逐页内容，每页包含 标题、核心观点、正文要点、视觉建议。当前阶段不用生成ppt
```

Use this structure:

```markdown
## PPT 大纲

### 基本信息
- 主题：
- 用途：
- 受众：
- 页数：
- 风格方向：
- 核心信息：

### 整体叙事
用 3-5 句话说明这套 PPT 的讲述逻辑。

### 逐页内容
| 页码 | 标题 | 核心观点 | 正文要点 | 视觉建议 |
|---:|---|---|---|---|
| 1 | ... | ... | ... | ... |
```

### Stage 1 Quality Rules

- Give every slide one clear job.
- Use titles that sound like something a presenter would say, not generic labels.
- Keep each slide concise enough to present live.
- Visual suggestions should be specific enough to guide design: layout, imagery, chart type, icon style, color mood, and density.
- Avoid adding too many pages. If the topic is broad, recommend a tight version and optional appendix.

End Stage 1 with a direct review question:

```text
请先 review 这个大纲：结构、页数、重点和视觉方向是否符合预期？确认后我再进入风格拼图阶段。
```

Do not generate images or PPT files until the user confirms the outline, unless the user explicitly asks to skip review.

## Stage 2: Generate Three Style Collages

Trigger this stage only after the user confirms the outline or asks to proceed with visual styles.

Use `imagegen` to create three different PPT collage schemes based on the approved outline. The collages are for style selection, not final slides.

Use this prompt intent, adapted to the actual deck:

```text
请基于ppt 大纲 和 逐页内容，先检查当前会话是否有可用的 `imagegen` 技能。如果有，请使用 `imagegen` 技能生成3版不同视觉风格的ppt 拼图方案；如果没有，请先告知用户需要启用图片生成能力。
任务目标
请根据这套ppt 主题，行业属性、内容密度、受众场景和叙事风格，自行选择3种最合适的视觉方向。并生成一张完整拼图。方便我比较整体风格。 页面节奏和高级感
输出要求：
1：生成3张ppt拼图
2：每张拼图必须包含整套ppt的所有页面缩略图，并保持正确页序
3：每个缩略图都应该是16:9的ppt页面
4：三版风格必须明显不同，不是简单换颜色
5：每一版内部必须使用统一视觉系统，包括字体层级、色彩系统、背景风格、图标样式、卡片、模板样式、页码样式
6：每一版都要像一套完整、正式、可落地的商业ppt方案，而不是零散的草稿
7：拼图用于选择方向、文字可以适当缩小。主标题、关键数字、核心图表和页面结构必须能看清
```

### Stage 2 Style Selection Guidance

Choose visual directions that differ in design logic, not only color:

- Example A: clean technology operating system style
- Example B: premium business consulting style
- Example C: warm illustrated training style

Adapt these to the actual audience and topic.

After generating the collages:

- Save every generated image into the project workspace or a clear output folder.
- Show the collage previews inline when possible.
- Summarize the three visual directions in plain Chinese.
- Ask the user to choose one:

```text
你更喜欢第几种风格？确认后我会按这个风格扩展成逐页高清视觉稿，并继续生成最终 PPT。
```

Do not enter Stage 3 until the user chooses a style.

## Stage 3: Create The Final PPT

Trigger this stage after the user selects a style.

The goal is to turn the selected collage style into a real PPT deliverable. There are two production routes:

- **Editable PPTX route, preferred:** Use the selected style as a blueprint and recreate slides with editable text, shapes, charts, and images through the `presentations` skill.
- **Image-backed PPT route:** Use this only when the user explicitly wants image slides, when exact raster visual fidelity matters more than editability, or when time is constrained.

### Expand The Selected Style

Use `imagegen` to generate one high-resolution 16:9 visual draft per slide. Generate one slide image at a time so each page can be checked.

Use this prompt intent, adapted to the selected style and approved outline:

```text
请基于 用户选择的第N种风格，先检查当前会话是否有可用的 `imagegen` 技能。如果有，请使用 `imagegen` 技能将拼图中的每一页依次扩展生成独立高清的16:9 单页ppt视觉稿；如果没有，请先告知用户需要启用图片生成能力。
任务目标：
这一步不是重新设计，也不是重新写内容，更不是在原图上裁剪，而是把已选定拼图的多页ppt 视觉方案 生成逐页高清单页图、拼图是视觉风格、版式、内容结构、页面顺序的母版，请严格参考拼图逐页还原
核心要求：
1）请识别拼图中的每一页，并按照拼图页面顺序依次生成单页
2）每次只生成一张完整ppt视觉稿。不要生成拼图、不要生成多页合成图
3）每张图必须是高清16：9横版画面，适合作为下一步可编辑pptx复刻蓝本
4）严格沿用选定拼图的视觉系统
5）每一页的版式应与拼图中的对应页面保持一致，但是需要放大为单页高清版本。细节更清晰更完整
6）主标题，核心观点，关键数字，页面的主要内容必须清晰可读
7）如果拼图中某些小字无法识别，严格使用ppt大纲/逐页内容进行书写内容
8）如果拼图中某些复杂图标无法识别，请按视觉关系和大致比例高清重绘，但不要凭空增加精确数据
```

### Build The PPTX

After single-page visuals are generated:

1. Use the `presentations` skill to create the PPTX.
2. Prefer editable reconstruction:
   - Use generated images as visual references.
   - Recreate titles, body copy, page numbers, simple diagrams, cards, charts, and tables as editable PPT objects.
   - Embed complex illustrations or backgrounds as images only when rebuilding them as editable objects would reduce quality.
3. If using image-backed slides, place each image full-slide at 16:9 and preserve the page order.
4. Render the PPT to preview images.
5. Create a montage preview.
6. Check for overflow, clipping, unreadable text, inconsistent page numbers, and incorrect slide order.
7. Fix issues before delivery.

### Stage 3 Final Response

Return:

- Final PPTX path
- Preview montage path if created
- Short note on whether the deck is editable reconstruction or image-backed
- Any known limitations

## Quality Bar

Beautiful PPTs should feel like actual delivery material, not wireframes.

Check for:

- Strong first-slide impression
- Clear page hierarchy
- Consistent typography, spacing, colors, icons, and page numbers
- Slide density suitable for the speaking scenario
- Visual suggestions translated into real design decisions
- No accidental crop, low-resolution screenshots, placeholder text, or unreadable small text
- No random decorative clutter unrelated to the topic

If the deck feels prototype-like, stop and improve the visual system before final delivery.

## Useful Follow-Up Questions

Ask these when the brief is incomplete:

- 这个 PPT 是给谁看的？他们最关心什么？
- 你希望讲多久，或者大概多少页？
- 有没有必须使用的品牌色、Logo、参考图或现有资料？
- 你更希望偏科技感、商业咨询感、培训课件感，还是产品发布感？
- 最终更看重可编辑，还是更看重视觉效果完全还原？

## Example Triggers

Use this skill for prompts like:

- “帮我做一份关于 AI 工具分享的 PPT”
- “先帮我出 PPT 大纲，review 没问题后再生成”
- “基于这个大纲生成三版 PPT 风格拼图”
- “把这个 PPT 美化一下，要高级感”
- “用 imagegen 先做视觉稿，再转成可编辑 PPT”
- “帮我生成一套正式可交付的商业汇报 PPT”
