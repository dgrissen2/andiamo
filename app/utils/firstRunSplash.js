import { isListenDeepLink } from './deepLinks';

export const FIRST_RUN_SPLASH_KEY = '@andiamo_first_run_splash_seen_v1';

export function getFirstRunSplashDecision({
  seenSplash,
  initialUrl,
  runtimeListenHandled = false,
}) {
  const isListenLaunch = isListenDeepLink(initialUrl);
  return {
    isListenLaunch,
    shouldShowSplash: !seenSplash && !isListenLaunch && !runtimeListenHandled,
  };
}
