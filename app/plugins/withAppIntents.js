const { withXcodeProject, withDangerousMod } = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

function stripQuotes(value) {
  return String(value || '').replace(/"/g, '');
}

function getOrCreateGroup(project, groupName, groupPath) {
  const groups = project.hash?.project?.objects?.PBXGroup || {};

  for (const [key, group] of Object.entries(groups)) {
    if (key.endsWith('_comment') || !group || typeof group !== 'object') {
      continue;
    }

    const name = stripQuotes(group.name);
    const existingPath = stripQuotes(group.path);
    if (name === groupName || existingPath === groupPath) {
      return { uuid: key };
    }
  }

  const created = project.addPbxGroup([], groupName, groupPath);
  const mainGroup = project.getFirstProject().firstProject.mainGroup;
  project.addToPbxGroup(created.uuid, mainGroup);
  return created;
}

function normalizeXcstringsFileRefs(project) {
  const pbxFileRefSection = project.pbxFileReferenceSection();
  for (const key of Object.keys(pbxFileRefSection)) {
    if (key.endsWith('_comment')) {
      continue;
    }
    const ref = pbxFileRefSection[key];
    if (!ref || !ref.name) {
      continue;
    }

    const name = stripQuotes(ref.name);
    if (!name.endsWith('.xcstrings')) {
      continue;
    }

    ref.lastKnownFileType = 'text.json.xcstrings';
    delete ref.explicitFileType;
    delete ref.fileEncoding;
    ref.includeInIndex = 0;
  }
}

function removeXcstringsFromSources(project, targetUuid) {
  const target = project.pbxNativeTargetSection()[targetUuid];
  if (!target || !Array.isArray(target.buildPhases)) {
    return;
  }

  const sourcePhaseUuid = target.buildPhases
    .map(phase => stripQuotes(phase.value))
    .find(uuid => {
      const phase = project.hash?.project?.objects?.PBXSourcesBuildPhase?.[uuid];
      return Boolean(phase);
    });

  if (!sourcePhaseUuid) {
    return;
  }

  const sourcePhase = project.hash.project.objects.PBXSourcesBuildPhase[sourcePhaseUuid];
  if (!Array.isArray(sourcePhase.files)) {
    return;
  }

  const buildFileSection = project.hash?.project?.objects?.PBXBuildFile || {};
  const sourceFileUuidsToRemove = new Set();

  for (const [key, entry] of Object.entries(buildFileSection)) {
    if (key.endsWith('_comment') || !entry || typeof entry !== 'object') {
      continue;
    }

    const fileRefComment = stripQuotes(entry.fileRef_comment);
    if (!fileRefComment.endsWith('.xcstrings')) {
      continue;
    }

    sourceFileUuidsToRemove.add(key);
    delete buildFileSection[key];
    delete buildFileSection[`${key}_comment`];
  }

  sourcePhase.files = sourcePhase.files.filter(file => {
    const uuid = stripQuotes(file.value);
    const comment = stripQuotes(file.comment);
    if (comment.endsWith('.xcstrings in Sources')) {
      return false;
    }
    return !sourceFileUuidsToRemove.has(uuid);
  });
}

function ensureResourcesGroup(project) {
  if (project.pbxGroupByName('Resources')) {
    return;
  }

  const resourcesGroup = project.addPbxGroup([], 'Resources');
  const mainGroup = project.getFirstProject().firstProject.mainGroup;
  project.addToPbxGroup(resourcesGroup.uuid, mainGroup);
}

/**
 * Adds App Intents (ListenIntent + AndiamoShortcuts) to the main iOS target.
 *
 * This makes "Listen with Andiamo" appear as a native shortcut in the
 * Shortcuts app and Control Center (iOS 18+), like ChatGPT/Perplexity.
 *
 * Steps:
 * 1. Copy Swift source files + AppShortcuts.xcstrings into ios/{AppName}/AppIntents/
 * 2. Add them to the Xcode project's main target
 * 3. Patch AppDelegate to call updateAppShortcutParameters() on launch
 */

function withCopySwiftFiles(config) {
  return withDangerousMod(config, [
    'ios',
    async (dangerousConfig) => {
      const projectRoot = dangerousConfig.modRequest.projectRoot;
      const platformRoot = dangerousConfig.modRequest.platformProjectRoot;
      const appName = dangerousConfig.modRequest.projectName;

      // Copy Swift files and xcstrings
      const srcDir = path.join(projectRoot, 'ios-native');
      const destDir = path.join(platformRoot, appName, 'AppIntents');

      if (!fs.existsSync(destDir)) {
        fs.mkdirSync(destDir, { recursive: true });
      }

      const filesToCopy = fs.readdirSync(srcDir).filter(
        f => f.endsWith('.swift') || f.endsWith('.xcstrings')
      );
      for (const file of filesToCopy) {
        fs.copyFileSync(path.join(srcDir, file), path.join(destDir, file));
      }

      // Patch AppDelegate to register App Shortcuts with explicit logs.
      const appDelegatePath = path.join(platformRoot, appName, 'AppDelegate.swift');
      if (fs.existsSync(appDelegatePath)) {
        let content = fs.readFileSync(appDelegatePath, 'utf8');

        // Add AppIntents import
        if (!content.includes('import AppIntents')) {
          content = content.replace(
            'import Expo',
            'import AppIntents\nimport Expo'
          );
        }

        const directRegistrationPattern = new RegExp(
          [
            String.raw`[ \t]*\/\/ Register App Shortcuts for Shortcuts app \/ Control Center`,
            String.raw`[\s\S]*?(ParolaShortcuts|AndiamoShortcuts)`,
            String.raw`\.updateAppShortcutParameters\(\)\s*\n[ \t]*}\s*\n`,
          ].join(''),
          'gm'
        );
        const launchRegistration = 'registerAppShortcutsIfAvailable(reason: "didFinishLaunching")';

        // Replace direct registration block (old plugin versions) with helper call.
        content = content.replace(
          directRegistrationPattern,
          `    ${launchRegistration}\n\n`
        );

        // Add helper call before the return in didFinishLaunching.
        const marker =
          'return super.application(application, didFinishLaunchingWithOptions: launchOptions)';
        if (content.includes(marker) && !content.includes(launchRegistration)) {
          const registration = `    ${launchRegistration}

    ${marker}`;
          content = content.replace(marker, registration);
        }

        // Add helper method with explicit logging.
        if (!content.includes('private func registerAppShortcutsIfAvailable(reason: String)')) {
          const methodInsertionMarker = '\n  // Linking API';
          const helperMethod = `
  private func registerAppShortcutsIfAvailable(reason: String) {
    NSLog("[AppIntents] Registering app shortcuts (%@)", reason)
    AndiamoShortcuts.updateAppShortcutParameters()
    NSLog("[AppIntents] Registered app shortcuts (%@)", reason)
  }

`;
          if (content.includes(methodInsertionMarker)) {
            content = content.replace(methodInsertionMarker, `${helperMethod}  // Linking API`);
          }
        }

        // Re-register when app becomes active (helps after install/update and resume).
        if (!content.includes('applicationDidBecomeActive')) {
          const activeMethod = `
  public override func applicationDidBecomeActive(_ application: UIApplication) {
    registerAppShortcutsIfAvailable(reason: "didBecomeActive")
    super.applicationDidBecomeActive(application)
  }

`;
          const insertionMarker = '\n  // Linking API';
          if (content.includes(insertionMarker)) {
            content = content.replace(insertionMarker, `${activeMethod}  // Linking API`);
          }
        }

        fs.writeFileSync(appDelegatePath, content);
      }

      return dangerousConfig;
    },
  ]);
}

function withAddFilesToXcode(config) {
  return withXcodeProject(config, (xcodeConfig) => {
    const project = xcodeConfig.modResults;
    const appName = xcodeConfig.modRequest.projectName;
    const targetUuid = project.getFirstTarget().uuid;

    const groupName = 'AppIntents';
    const groupPath = `${appName}/${groupName}`;
    const group = getOrCreateGroup(project, groupName, groupPath);
    ensureResourcesGroup(project);
    removeXcstringsFromSources(project, targetUuid);

    // Add each Swift file to the main target as source
    const srcDir = path.join(
      xcodeConfig.modRequest.platformProjectRoot,
      appName,
      'AppIntents'
    );

    if (fs.existsSync(srcDir)) {
      const swiftFiles = fs.readdirSync(srcDir).filter(f => f.endsWith('.swift'));
      for (const file of swiftFiles) {
        project.addSourceFile(
          file,
          { target: targetUuid },
          group.uuid
        );
      }

      // Add string catalogs to Resources (not Sources).
      const xcstringsFiles = fs.readdirSync(srcDir).filter(f => f.endsWith('.xcstrings'));
      for (const file of xcstringsFiles) {
        project.addResourceFile(
          file,
          { target: targetUuid, lastKnownFileType: 'text.json.xcstrings' },
          group.uuid
        );
      }

      normalizeXcstringsFileRefs(project);
    }

    return xcodeConfig;
  });
}

module.exports = function withAppIntents(config) {
  config = withCopySwiftFiles(config);
  config = withAddFilesToXcode(config);
  return config;
};
