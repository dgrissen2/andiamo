export function productionPromptKey(prompt) {
  if (!prompt || typeof prompt !== 'object') return '';
  return [
    prompt.id || '',
    prompt.prompt_en || prompt.text || prompt.prompt || '',
    prompt.target_it || '',
    prompt.tense || '',
    prompt.person || '',
  ].join('|');
}

function shortHash(text) {
  const raw = String(text || '0');
  let hash = 0;
  for (let i = 0; i < raw.length; i += 1) {
    hash = ((hash << 5) - hash + raw.charCodeAt(i)) | 0;
  }
  return Math.abs(hash).toString(36);
}

export function fallbackPromptId(drillType, prompt) {
  if (prompt?.id) return `${drillType}_${prompt.id}`;
  return `${drillType}_${shortHash(productionPromptKey(prompt))}`;
}
