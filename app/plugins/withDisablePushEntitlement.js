/**
 * Removes the aps-environment (Push Notifications) entitlement from the
 * built iOS project.
 *
 * Free Apple Developer accounts cannot provision apps with Push Notifications.
 * This plugin strips the entitlement so the app can be signed and deployed.
 *
 * How it works: Wraps the existing entitlements mod chain so our deletion
 * runs AFTER expo-notifications (via autolinking) has added aps-environment.
 * Using withEntitlementsPlist directly doesn't work because our mod would
 * run BEFORE expo-notifications' autolinked mod.
 *
 * To re-enable: remove this plugin from app.json and get a paid Apple
 * Developer account ($99/year). All JS notification code remains intact.
 */
module.exports = function withDisablePushEntitlement(config) {
  if (!config.mods) config.mods = {};
  if (!config.mods.ios) config.mods.ios = {};

  const originalMod = config.mods.ios.entitlements;
  if (originalMod) {
    config.mods.ios.entitlements = async (modConfig) => {
      const result = await originalMod(modConfig);
      if (result.modResults && result.modResults['aps-environment']) {
        delete result.modResults['aps-environment'];
      }
      return result;
    };
  }

  return config;
};
