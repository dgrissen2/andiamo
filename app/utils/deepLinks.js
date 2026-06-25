export function isListenDeepLink(url) {
  return /^(andiamo|parola):\/\/listen(?:[/?#]|$)/.test(url || '');
}
