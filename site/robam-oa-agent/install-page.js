'use strict';
const button=document.getElementById('copy-install');
button?.addEventListener('click',async()=>{
 const field=document.getElementById('install-prompt');
 const status=document.getElementById('copy-status');
 try { await navigator.clipboard.writeText(field.value); status.textContent='已复制。粘贴到 Codex 或 WorkBuddy 即可。'; }
 catch { field.focus(); field.select(); status.textContent='话术已选中，请复制后粘贴到你的 Agent。'; }
});
