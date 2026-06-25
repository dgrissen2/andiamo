import AppIntents
import UIKit

struct ListenIntent: AppIntent {
    static let title: LocalizedStringResource = "Listen with Andiamo"
    static let description: IntentDescription =
        "Opens Andiamo and starts listening for an Italian word to translate"
    static var openAppWhenRun: Bool = true

    @MainActor
    func perform() async throws -> some IntentResult {
        await UIApplication.shared.open(URL(string: "andiamo://listen")!)
        return .result()
    }
}
