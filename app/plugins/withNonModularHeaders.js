const { withPodfile, withXcodeProject } = require('@expo/config-plugins');

/**
 * React Native Firebase with static frameworks requires build setting
 * fixes for Xcode 16+ module compilation.
 *
 * buildReactNativeFromSource (in expo-build-properties) handles the main
 * module conflict. These settings are defense-in-depth for edge cases.
 */
function withPodfileSettings(config) {
  return withPodfile(config, (podfileConfig) => {
    const contents = podfileConfig.modResults.contents;

    const hook = `
    # Allow non-modular headers for React Native Firebase static frameworks
    installer.pods_project.build_configurations.each do |bc|
      bc.build_settings['CLANG_ALLOW_NON_MODULAR_INCLUDES_IN_FRAMEWORK_MODULES'] = 'YES'
    end
    installer.pods_project.targets.each do |target|
      target.build_configurations.each do |bc|
        bc.build_settings['CLANG_ALLOW_NON_MODULAR_INCLUDES_IN_FRAMEWORK_MODULES'] = 'YES'
      end
    end
`;

    podfileConfig.modResults.contents = contents.replace(
      'post_install do |installer|',
      `post_install do |installer|${hook}`
    );

    return podfileConfig;
  });
}

function withXcodeSettings(config) {
  return withXcodeProject(config, (xcodeConfig) => {
    const project = xcodeConfig.modResults;
    project.addBuildProperty(
      'CLANG_ALLOW_NON_MODULAR_INCLUDES_IN_FRAMEWORK_MODULES',
      'YES'
    );
    return xcodeConfig;
  });
}

module.exports = function withNonModularHeaders(config) {
  config = withPodfileSettings(config);
  config = withXcodeSettings(config);
  return config;
};
