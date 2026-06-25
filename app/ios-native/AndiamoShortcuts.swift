import AppIntents

struct AndiamoShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: ListenIntent(),
            phrases: [
                "Listen with \(.applicationName)",
                "Capture with \(.applicationName)",
            ],
            shortTitle: "Listen with Andiamo",
            systemImageName: "mic.fill"
        )
    }
}
