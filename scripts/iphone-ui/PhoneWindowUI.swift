import XCTest

// One session, real XCTest taps/keyboard/gestures; never injected DOM or state.
@MainActor
final class PhoneWindowUI: XCTestCase {
    private let environment = ProcessInfo.processInfo.environment
    private var app: XCUIApplication!
    private var productRole: String?
    private var retainedMapTitle: String?

    private var appleLAN: Bool { environment["KIWIX_NEARBY_TOPOLOGY"] == "apple-lan" }

    private func prepareNearbyNetwork() throws {
        if appleLAN {
            // Native Apple transport can use available LAN/P2P connectivity.
            // No current snapshot distinguishes infrastructure from AWDL.
            logLine("KIWIX_NETWORK_PRECONDITION apple-lan; actual-interface=unmeasured")
        } else {
            try prepareRouterlessNetwork()
        }
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
        guard let device = environment["KIWIX_DEVICE"], !device.isEmpty,
              environment["KIWIX_PHONE_WINDOW"] == "START-\(device)",
              let bundle = environment["KIWIX_APP_ID"], !bundle.isEmpty else {
            throw NSError(domain: "PhoneWindowAuthorization", code: 1)
        }
        if ["comparison", "nearby"].contains(environment["KIWIX_MODE"] ?? "") {
            executionTimeAllowance = try budget()
        } else {
            executionTimeAllowance = 300
        }
        app = XCUIApplication(bundleIdentifier: bundle)
        marker("started")
    }

    private func budget() throws -> TimeInterval {
        guard let raw = environment["KIWIX_DEADLINE"], let deadline = Double(raw) else {
            throw NSError(domain: "MissingDeadline", code: 1)
        }
        let remaining = deadline - Date().timeIntervalSince1970 - 3
        guard remaining > 0 else { throw NSError(domain: "PhoneWindowDeadline", code: 1) }
        return remaining
    }

    private func scoped(_ value: String) -> String {
        productRole.map { "\($0)/\(value)" } ?? value
    }

    private func logLine(_ value: String) {
        print(value.replacingOccurrences(of: "\n", with: "\\n").replacingOccurrences(of: "\r", with: "\\r"))
        fflush(stdout)
    }


    private func marker(_ phase: String) {
        print("KIWIX_WINDOW \(scoped(phase)) \(Date().timeIntervalSince1970)")
        fflush(stdout)
    }

    private func capture(_ phase: String) throws {
        _ = try budget()
        let image = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        image.name = "\(scoped(phase))-screen"
        image.lifetime = .keepAlways
        add(image)
        if phase == "unexpected-state" {
            // Full article trees are large and expensive to serialize. Preserve
            // screenshots at every checkpoint; collect the tree only on failure.
            _ = try budget()
            let tree = XCTAttachment(string: app.debugDescription)
            tree.name = "\(scoped(phase))-hierarchy"
            tree.lifetime = .keepAlways
            add(tree)
        }
        marker(phase)
    }

    private func reject(_ message: String) throws -> Never {
        logLine("KIWIX_FAILURE \(scoped(message))")
        // Capture the actual failing surface once, while still inside the action
        // deadline. The host permits only bounded result-file finalization next.
        do {
            try capture("unexpected-state")
        } catch {
            print("KIWIX_DIAGNOSTIC unavailable: \(error)")
            fflush(stdout)
        }
        XCTFail(message)
        throw NSError(domain: "UnexpectedUI", code: 1,
                      userInfo: [NSLocalizedDescriptionKey: message])
    }

    private func requireNoWorkbenchError(at phase: String) throws {
        _ = try budget()
        // This is the Workbench shell's global banner action, not article
        // content. A successful article load can coexist with a failed handoff.
        let dismiss = app.buttons.matching(NSPredicate(format: "label == %@", "Dismiss error"))
        if dismiss.allElementsBoundByAccessibilityElement.contains(where: usable) {
            try reject("Workbench displayed an error at \(phase)")
        }
    }

    /// Select a retained reader tab only when its exact controls resolve.
    /// Only the Nearby sender may dismiss an unmatched drawer and try the
    /// Library card. Reader fixtures must leave the failed surface untouched.
    private func selectRetainedTab(_ title: String, allowLibraryFallback: Bool = false) throws -> Bool {
        // Foreground activation can precede restoration of the web view's
        // accessibility tree. Wait for the exact controls, not just the app.
        func waitForControl(_ resolve: @escaping () -> XCUIElement?) throws -> XCUIElement? {
            var control: XCUIElement?
            let expectation = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
                guard (try? self.budget()) != nil else { return false }
                control = resolve()
                return control != nil
            }, object: nil)
            let result = XCTWaiter.wait(for: [expectation], timeout: min(8, try budget()))
            _ = try budget()
            return result == .completed ? control : nil
        }
        let trigger = app.buttons.matching(NSPredicate(format:
            "label == %@ OR identifier == %@", "Open reader tabs", "Open reader tabs"))
        guard let open = try waitForControl({
            let matches = trigger.allElementsBoundByAccessibilityElement.filter { self.usable($0) }
            return matches.count == 1 ? matches[0] : nil
        }) else { return false }
        try tap(open)
        let strip = app.otherElements.matching(NSPredicate(format:
            "label == %@ OR label == %@", "Open reader tabs", "Open reader tabs, navigation"))
        let selectLabel = NSPredicate(format: "label == %@", title)
        let closeLabel = NSPredicate(format: "label == %@", "Close \(title)")
        guard let tab = try waitForControl({
            guard strip.count == 1 else { return nil }
            let drawer = strip.firstMatch
            guard drawer.buttons.matching(closeLabel).count == 1 else { return nil }
            let matches = drawer.buttons.matching(selectLabel).allElementsBoundByAccessibilityElement
            return matches.count == 1 && self.usable(matches[0]) ? matches[0] : nil
        }) else {
            if allowLibraryFallback {
                let close = strip.buttons.matching(NSPredicate(format: "label == %@", "Close"))
                if close.count == 1, usable(close.firstMatch) { try tap(close.firstMatch) }
            }
            return false
        }
        _ = try budget()
        tab.tap()
        return true
    }

    /// Fixture flows require the retained tab; the Nearby sender may fall back.
    private func selectFixtureTab(_ title: String) throws {
        guard try selectRetainedTab(title) else {
            try reject("Expected uniquely usable retained reader tab: \(title)")
        }
    }

    private func usable(_ element: XCUIElement) -> Bool {
        guard let snapshot = try? element.snapshot() else { return false }
        let frame = snapshot.frame
        // Native accessibility snapshots can include zero-sized WebViews with infinite origins.
        // Asking XCTest to hit-test those records an error instead of false.
        guard frame.origin.x.isFinite, frame.origin.y.isFinite,
              frame.width.isFinite, frame.height.isFinite,
              frame.width > 0, frame.height > 0 else { return false }
        // Hittability is not stable for remote/nested elements on every OS
        // build; a visible, enabled, finite control is the admission here and
        // taps fall back to a frame coordinate.
        return snapshot.isEnabled
    }

    private func one(_ query: XCUIElementQuery, _ description: String,
                     timeout: TimeInterval = 30,
                     select: @escaping ([XCUIElement]) -> XCUIElement? = { $0.count == 1 ? $0[0] : nil },
                     accepting: @escaping (XCUIElement) -> Bool = { _ in true }) throws -> XCUIElement {
        logLine("KIWIX_STAGE \(scoped(description))")
        let remaining = try budget()
        var selected: XCUIElement?
        let expectation = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            guard (try? self.budget()) != nil else { return false }
            // Bind to accessibility identities, not indices that can move while
            // the page loads. Reject structural non-matches before remote
            // geometry/hit-point queries, and retain this one evaluated result.
            let matches = query.allElementsBoundByAccessibilityElement.filter {
                accepting($0) && self.usable($0)
            }
            selected = select(matches)
            return selected != nil
        }, object: nil)
        guard XCTWaiter.wait(for: [expectation], timeout: min(timeout, remaining)) == .completed else {
            try reject("Expected exactly one hittable \(description)")
        }
        _ = try budget()
        guard let selected else { try reject("Element became unavailable: \(description)") }
        return selected
    }

    private func firstVisible(_ query: XCUIElementQuery, _ description: String,
                              timeout: TimeInterval = 5,
                              accepting: @escaping (XCUIElement) -> Bool = { _ in true }) throws -> XCUIElement {
        logLine("KIWIX_STAGE \(scoped(description))")
        let remaining = try budget()
        var selected: XCUIElement?
        let expectation = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            guard (try? self.budget()) != nil else { return false }
            selected = query.allElementsBoundByAccessibilityElement.first {
                accepting($0) && self.usable($0)
            }
            return selected != nil
        }, object: nil)
        guard XCTWaiter.wait(for: [expectation], timeout: min(timeout, remaining)) == .completed else {
            try reject("No visible \(description)")
        }
        _ = try budget()
        guard let selected else { try reject("Element became unavailable: \(description)") }
        return selected
    }

    /// Tap a visible control even when XCTest cannot hit-test it directly.
    @discardableResult
    private func tap(_ element: XCUIElement) throws -> XCUIElement {
        if (try? element.isHittable) == true {
            _ = try budget()
            element.tap()
            return element
        }
        // Coordinate fallback is only licensed for a visible, enabled control
        // that no keyboard, sheet or alert frame covers at its center.
        guard finiteGeometry(element), element.isEnabled else {
            try? reject("Control is not visibly interactive: \(element)")
            return element
        }
        let frame = element.frame
        let center = CGPoint(x: frame.midX, y: frame.midY)
        let window = app.windows.firstMatch.frame
        let visible = frame.intersection(window)
        guard window.contains(center), !visible.isNull,
              visible.width * visible.height >= 0.5 * frame.width * frame.height else {
            try? reject("Control is clipped or off-screen: \(element)")
            return element
        }
        var covering: [XCUIElement] = []
        covering.append(contentsOf: app.keyboards.allElementsBoundByAccessibilityElement)
        covering.append(contentsOf: app.sheets.allElementsBoundByAccessibilityElement)
        covering.append(contentsOf: app.alerts.allElementsBoundByAccessibilityElement)
        if covering.contains(where: { $0.exists && $0.frame.contains(center) }) {
            try? reject("Control is obscured at its center: \(element)")
            return element
        }
        _ = try budget()
        element.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        return element
    }

    private func button(_ label: String) throws -> XCUIElement {
        try one(app.buttons.matching(NSPredicate(format: "label == %@ OR identifier == %@", label, label)), label)
    }

    private func workbenchLibraryButtons() -> XCUIElementQuery {
        // The shell adds the formatted book count to this navigation button's AX label.
        app.webViews.buttons.matching(NSPredicate(format: "label MATCHES %@",
            #"Library(, [0-9]+(,[0-9]{3})*)?"#))
    }

    private func openWorkbenchLibrary() throws {
        try one(workbenchLibraryButtons(), "Workbench Library", accepting: { $0.isHittable }).tap()
    }

    private func animalResult(after field: XCUIElement) throws -> XCUIElement {
        let query = app.buttons.matching(NSPredicate(format:
            "label == %@ OR identifier == %@", "Animal", "Animal"))
        return try firstVisible(query, "Animal search result", timeout: 10,
                                accepting: { $0.frame.minY > field.frame.maxY })
    }

    private func workbenchAnimalResult() throws -> XCUIElement {
        let regions = app.webViews.otherElements.matching(NSPredicate(format:
            "label == %@ OR label == %@", "Search results, region", "Search results"))
        let rows = regions.otherElements.matching(NSPredicate(format: "label == %@", "article"))
            .containing(.button, identifier: "Animal")
        logLine("KIWIX_STAGE \(scoped("Wikipedia 100 Animal result"))")
        let stop = ProcessInfo.processInfo.systemUptime + min(10, try budget())
        while ProcessInfo.processInfo.systemUptime < stop {
            _ = try budget()
            var selected: XCUIElement?
            // Read each bound row once, outside XCTWaiter: the remote WebKit
            // snapshot can otherwise be interrupted midway through evaluation.
            for row in rows.allElementsBoundByAccessibilityElement {
                _ = try budget()
                guard ProcessInfo.processInfo.systemUptime < stop else { break }
                let children = try row.snapshot().children
                let books = children.filter { $0.elementType == .staticText }
                guard books.count == 1, books[0].label == "Wikipedia 100" else { continue }
                let buttons = children.filter { $0.elementType == .button && $0.label == "Animal" }
                guard buttons.count == 1, buttons[0].isEnabled, !buttons[0].frame.isEmpty else {
                    try reject("Expected one enabled Animal title in the Wikipedia 100 result")
                }
                guard selected == nil else { try reject("Ambiguous Wikipedia 100 Animal result") }
                selected = row.children(matching: .button).matching(NSPredicate(format: "label == %@", "Animal")).firstMatch
            }
            _ = try budget()
            guard ProcessInfo.processInfo.systemUptime < stop else { break }
            if let selected { return selected }
            let delay = min(0.25, stop - ProcessInfo.processInfo.systemUptime, try budget())
            if delay > 0 { Thread.sleep(forTimeInterval: delay) }
        }
        try reject("No Wikipedia 100 Animal title in Search results")
    }

    /// The library is a scrolling list; a fixture card below the fold is not
    /// hittable. Scroll until the exact button is hittable, then let `one`
    /// report the precise failure if it never appears.
    private func scrollToButton(_ label: String) throws -> XCUIElement {
        let query = app.buttons.matching(NSPredicate(format: "label == %@ OR identifier == %@", label, label))
        for _ in 0..<10 {
            let matches = query.allElementsBoundByAccessibilityElement.filter { self.usable($0) }
            if matches.count == 1 { return matches[0] }
            if matches.count > 1 { break }
            app.swipeUp()
            _ = try budget()
        }
        return try button(label)
    }

    private func allowNearbyPrompts() throws {
        guard let app else { try reject("Application not initialized") }
        let owners = [app, XCUIApplication(bundleIdentifier: "com.apple.springboard")]
        for owner in owners {
            for alert in owner.alerts.allElementsBoundByAccessibilityElement {
                guard alert.exists else { continue }
                let message = alert.label + " " + alert.staticTexts.allElementsBoundByAccessibilityElement.map(\.label).joined(separator: " ")
                guard message.localizedCaseInsensitiveContains("Kiwix") else { continue }
                for label in ["Allow", "Allow While Using App", "Allow Once", "OK"] {
                    let allow = alert.buttons[label]
                    if allow.exists && allow.isHittable {
                        allow.tap()
                        Thread.sleep(forTimeInterval: 0.5)
                        break
                    }
                }
            }
        }
    }

    private func scrollIntoVisibleArea(_ element: XCUIElement, maxSwipes: Int = 12) throws -> XCUIElement {
        guard let app else { try reject("Application not initialized") }
        let window = app.windows.firstMatch.frame
        let nav = workbenchLibraryButtons().firstMatch
        let navAtBottom = nav.exists && finiteGeometry(nav) && nav.frame.minY > window.midY
        let bottom = navAtBottom ? nav.frame.minY : window.maxY - 20
        let visible = CGRect(x: window.minX, y: window.minY,
                             width: window.width, height: max(0, bottom - window.minY))
        let content = app.webViews.firstMatch
        for _ in 0..<maxSwipes {
            if element.exists && finiteGeometry(element) {
                let frame = element.frame
                if frame.minY >= visible.minY && frame.maxY <= visible.maxY { return element }
            }
            if content.exists { content.swipeUp() } else { app.swipeUp() }
            Thread.sleep(forTimeInterval: 0.25)
            _ = try budget()
        }
        guard element.exists && finiteGeometry(element) else {
            try reject("Element disappeared before scrolling into view")
        }
        let frame = element.frame
        guard frame.minY >= visible.minY && frame.maxY <= visible.maxY else {
            try reject("Element did not scroll into view")
        }
        return element
    }

    private func searchBooksControl() throws -> XCUIElement {
        // The observed reader exposes no button-role match for this name.
        // Keep the exact name and uniqueness checks without assuming its role.
        try one(app.descendants(matching: .any).matching(NSPredicate(format:
            "label == %@ OR identifier == %@", "Search books", "Search books")), "Search books")
    }

    private func readerNavigationControl() throws -> XCUIElement {
        let named = NSPredicate(format: "label == %@", "Reader navigation")
        // WebKit exposes the dialog trigger and its containing toolbar as Other.
        // The actionable named leaf is unique; the toolbar is not the trigger.
        return try one(app.otherElements.matching(named), "Reader navigation trigger",
                       accepting: { $0.descendants(matching: .any).matching(named).count == 0 })
    }

    private func archiveWebView() throws -> XCUIElement {
        // XCTest exposes nested accessibility wrappers for one document.
        // Select its visible leaf, not an incidental wrapper count or label.
        // Map probes/drags require a genuinely hittable document, not merely
        // a visible leaf.
        try one(app.webViews, "visible archive document", accepting: {
            $0.descendants(matching: .webView).count == 0 && $0.isHittable
        })
    }

    /// Read-only document selection: the same unique leaf, without a hit point.
    /// Some OS releases refuse hit-testing a nested WKWebView even while the
    /// article is fully visible; text reading and app screenshots do not need one.
    private func visibleArchiveWebView(containing fragment: String? = nil) throws -> XCUIElement {
        logLine("KIWIX_STAGE \(scoped("visible archive document"))")
        let remaining = try budget()
        var selected: XCUIElement?
        let expectation = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            guard (try? self.budget()) != nil else { return false }
            let leaves = self.app.webViews.allElementsBoundByAccessibilityElement.filter {
                $0.descendants(matching: .webView).count == 0 && self.finiteGeometry($0)
            }
            // Single document: no content query needed.
            if leaves.count == 1 {
                selected = leaves[0]
                return true
            }
            guard let fragment else {
                selected = nil
                return false
            }
            // Several retained tabs keep a document webview each. Bind the one
            // that holds this run's expected content; each remote query is slow.
            let matches = leaves.filter {
                $0.descendants(matching: .staticText)
                    .matching(NSPredicate(format: "label CONTAINS[c] %@", fragment)).count > 0
            }
            selected = matches.count == 1 ? matches[0] : nil
            return selected != nil
        }, object: nil)
        guard XCTWaiter.wait(for: [expectation], timeout: min(120, remaining)) == .completed else {
            try reject("Expected exactly one visible archive document")
        }
        _ = try budget()
        guard let selected else { try reject("Element became unavailable: visible archive document") }
        return selected
    }

    /// Geometry only; WebKit's enabled flag and hit-testing are not document authority.
    private func finiteGeometry(_ element: XCUIElement) -> Bool {
        guard let snapshot = try? element.snapshot() else { return false }
        let frame = snapshot.frame
        return frame.origin.x.isFinite && frame.origin.y.isFinite
            && frame.width.isFinite && frame.height.isFinite
            && frame.width > 0 && frame.height > 0
    }

    private func text(_ fragment: String, in archive: XCUIElement, exact: Bool = false) throws {
        logLine("KIWIX_STAGE \(scoped("article body: \(fragment)"))")
        let content = archive.descendants(matching: .staticText)
            .matching(NSPredicate(format: exact ? "label == %@" : "label CONTAINS[c] %@", fragment)).firstMatch
        guard content.waitForExistence(timeout: min(30, try budget())) else {
            try reject("Actual article content missing: \(fragment)")
        }
    }

    private func timed(_ label: String, _ action: () throws -> Void) throws {
        _ = try budget()
        let start = ProcessInfo.processInfo.systemUptime
        try action()
        print("KIWIX_TIMING \(label) \(ProcessInfo.processInfo.systemUptime - start)")
        fflush(stdout)
    }

    private func activateProduct(_ role: String) throws {
        productRole = role
        let key = role == "ours" ? "KIWIX_APP_ID" : "KIWIX_BASELINE_ID"
        guard let identifier = environment[key], !identifier.isEmpty else {
            try reject("Missing comparison app identity")
        }
        app = XCUIApplication(bundleIdentifier: identifier)
        try timed("\(role)_activation_to_foreground_observation_seconds") {
            app.activate()
            guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
                try reject("Comparison application did not become foreground")
            }
        }
    }

    private func filesCell(_ identifier: String, in collection: XCUIElement,
                           description: String) throws -> XCUIElement {
        logLine("KIWIX_STAGE \(scoped(description))")
        let query = collection.cells.matching(NSPredicate(format: "identifier == %@", identifier))
        let stop = Date().addingTimeInterval(min(40, try budget()))
        func anchor() throws -> (String, CGRect) {
            let view = try collection.snapshot()
            guard let first = view.children.first(where: {
                $0.elementType == .cell && $0.frame.intersects(view.frame)
            }) else { return ("", .null) }
            return (first.identifier, first.frame.integral)
        }
        // Check the restored viewport first. Walk toward the top until the
        // visible row stops moving, then scan from there toward the bottom.
        var towardTop = true
        while Date() < stop {
            let matches = query.allElementsBoundByAccessibilityElement
            guard matches.count <= 1 else { try reject("Ambiguous \(description)") }
            if let cell = matches.first, cell.isHittable { return cell }
            let before = try anchor()
            guard Date() < stop else { break }
            _ = try budget()
            if towardTop {
                collection.swipeDown(velocity: .slow)
            } else {
                collection.swipeUp(velocity: .slow)
            }
            if try anchor() == before {
                if !towardTop { break }
                towardTop = false
            }
        }
        try reject("Could not find a hittable \(description) in Files")
    }

    // The Files picker can start at Recents or remember the last folder.
    // Select only the authorized basename in this product's local Documents.
    private func selectSimulatorFixture(_ filename: String, request: String) throws {
        guard filename.range(of: #"^kiwix-window-[a-f0-9]{32}-(wiki|map|hawaii)\.zim$"#,
                             options: .regularExpression) != nil else {
            try reject("Invalid simulator fixture basename")
        }
        let own = productRole == "ours"
        let folder = own ? "Kiwix" : "Kiwix Upstream"
        if own {
            try openWorkbenchLibrary()
            try one(app.webViews.buttons.matching(NSPredicate(format: "label == %@", "Library actions")),
                    "Library actions", accepting: { $0.isHittable }).tap()
            try one(app.webViews.buttons.matching(NSPredicate(format: "label == %@", "Import a managed copy")),
                    "Import a managed copy", accepting: { $0.isHittable }).tap()
        } else {
            try openNativeLibrary()
            try one(nativeOpenedImportAction(), "native Opened import", accepting: { $0.isHittable }).tap()
        }
        let picker = app.otherElements["Browse View (Picker)"]
        if !picker.waitForExistence(timeout: min(2, try budget())) {
            let browse = try one(app.buttons.matching(NSPredicate(format: "label == %@", "Browse")),
                                 "Files Browse tab", accepting: { $0.isHittable })
            _ = try budget()
            browse.tap()
        }
        let localID = "DOC.browsingRoot Source: com.apple.FileProvider.LocalStorage, Title: "
        let local = picker.otherElements.matching(NSPredicate(format: "identifier BEGINSWITH %@", localID))
        let locationID = "DOC.sidebar.item.On My iPhone"
        let navigation = picker.descendants(matching: .any).matching(NSPredicate(format:
            "identifier IN %@", [locationID, "BackButton"]))
        // Enter the local provider from Locations even if the picker resumed
        // in a folder with a plausible but untrusted name or breadcrumb.
        let stop = Date().addingTimeInterval(min(60, try budget()))
        logLine("KIWIX_STAGE \(scoped("Files Locations navigation"))")
        while true {
            guard Date() < stop else { try reject("Files did not reach Locations") }
            // Read type, identity and geometry in one AX snapshot per candidate.
            // Individual property queries each re-read the presenting app's tree.
            var resolved: (element: XCUIElement, enter: Bool)?
            let ready = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
                guard (try? self.budget()) != nil else { return false }
                let matches = navigation.allElementsBoundByAccessibilityElement.compactMap { element
                    -> (element: XCUIElement, enter: Bool)? in
                    guard let state = try? element.snapshot(), state.isEnabled,
                          !state.frame.isEmpty, !state.frame.isInfinite else { return nil }
                    let enter = state.elementType == .cell && state.identifier == locationID
                    guard enter || (state.elementType == .button && state.identifier == "BackButton"),
                          element.isHittable else { return nil }
                    return (element, enter)
                }
                resolved = matches.count == 1 ? matches[0] : nil
                return resolved != nil
            }, object: nil)
            guard XCTWaiter.wait(for: [ready], timeout: max(0, stop.timeIntervalSinceNow)) == .completed,
                  let control = resolved else { try reject("Files did not reach Locations") }
            guard Date() < stop else { try reject("Files did not reach Locations") }
            _ = try budget()
            control.element.tap()
            if control.enter { break }
        }
        let root = local.matching(NSPredicate(format: "identifier == %@", localID + "On My iPhone"))
        _ = try one(root.navigationBars.staticTexts.matching(NSPredicate(format: "label == %@", "On My iPhone")),
                    "On My iPhone storage root")
        let fileView = NSPredicate(format: "identifier == %@", "File View")
        let rootCollection = try one(root.collectionViews.matching(fileView), "local Files collection")
        let appFolder = try filesCell("\(folder), Container", in: rootCollection, description: "local \(folder) folder")
        _ = try budget()
        appFolder.tap()
        // On iOS 26.5 the provider wrapper's Title changes in some picker
        // presentations. Bind to the same provider plus the folder's own bar.
        let bars = local.navigationBars.matching(identifier: "FullDocumentManagerViewControllerNavigationBar")
        _ = try one(bars, "Files \(folder) Documents location", accepting: { bar in
            guard let state = try? bar.snapshot() else { return false }
            return state.children.contains {
                $0.elementType == .button && $0.identifier == "BackButton" && $0.label == "On My iPhone"
            } && state.children.contains {
                $0.elementType == .button && $0.label == "\(folder), Actions Menu"
            }
        })
        let documentsCollection = try one(local.collectionViews.matching(fileView), "local \(folder) Files collection")
        let file = try filesCell("\(filename), zim", in: documentsCollection, description: "authorized local fixture \(filename)")
        try capture(request == "wiki-file" ? "wiki-intake" : "map-intake")
        _ = try budget()
        file.tap()
        let confirm = picker.buttons.matching(NSPredicate(format: "label == %@", "Open"))
        let open = try one(confirm, "Files Open selected fixture", accepting: { $0.isHittable })
        _ = try budget()
        open.tap()
        guard picker.waitForNonExistence(timeout: min(12, try budget())) else {
            try reject("Files did not dismiss after opening the authorized fixture")
        }
    }

    private func rendezvous(_ name: String, checkpoint: Bool,
                            whileWaiting: (() throws -> Void)? = nil) throws {
        guard let role = productRole ?? (environment["KIWIX_MODE"] == "acceptance" ? "ours" : nil),
              let nonce = environment["KIWIX_CHECKPOINT_NONCE"],
              nonce.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil,
              let rawDeadline = environment["KIWIX_DEADLINE"], let deadline = Double(rawDeadline),
              let identifier = environment[role == "ours" ? "KIWIX_APP_ID" : "KIWIX_BASELINE_ID"],
              let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else {
            try reject("Missing authorized runner-private rendezvous identity")
        }
        let phase = "\(role)/\(name)"
        let slug = phase.replacingOccurrences(of: "/", with: "-")
        let ack = documents.appendingPathComponent("checkpoint-\(nonce)-\(slug).json")
        try FileManager.default.createDirectory(at: documents, withIntermediateDirectories: true)
        let comparisonCheckpoint = checkpoint && environment["KIWIX_MODE"] == "comparison"
        if checkpoint {
            if comparisonCheckpoint && role == "ours" { try requireNoWorkbenchError(at: name) }
            try capture(name)
        }
        let kind = checkpoint ? "KIWIX_CHECKPOINT" : "KIWIX_REQUEST"
        logLine("\(kind) \(phase) \(nonce)")
        let localDeadline = Date().addingTimeInterval(min(name == "sender-ready" ? 240 : 90, try budget()))
        let ending = Data(("\"complete\":\"KIWIX_ACK_END_\(nonce)\"}\n").utf8)
        while Date() < localDeadline {
            _ = try budget()
            try whileWaiting?()
            guard app.state == .runningForeground else {
                try reject("Application left foreground during \(phase)")
            }
            logLine("KIWIX_FOREGROUND \(phase) \(nonce) \(identifier) \(Date().timeIntervalSince1970)")
            if FileManager.default.fileExists(atPath: ack.path) {
                let values = try ack.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
                guard values.isRegularFile == true, values.isSymbolicLink != true,
                      (values.fileSize ?? 4097) <= 4096 else {
                    try reject("Rendezvous receipt is not a bounded regular runner-owned file")
                }
                let data = try Data(contentsOf: ack)
                // A container copy may expose an incomplete file. Only the final
                // marker licenses parsing; no product UI action is retried here.
                if data.suffix(ending.count) == ending,
                   let decoded = try? JSONSerialization.jsonObject(with: data),
                   let value = decoded as? [String: Any] {
                    guard value["schema"] as? Int == 1,
                          value["nonce"] as? String == nonce,
                          value["phase"] as? String == phase, value["app_id"] as? String == identifier,
                          value["deadline"] as? Double == deadline,
                          value["complete"] as? String == "KIWIX_ACK_END_\(nonce)" else {
                        try reject("Stale or mismatched rendezvous receipt")
                    }
                    if let binding = environment["KIWIX_NEARBY_BINDING"],
                       value["nearby_binding"] as? String != binding {
                        try reject("Nearby acknowledgement does not match this device and frozen source")
                    }
                    if let failure = value["failure"] as? String {
                        try reject("Host stopped: \(failure)")
                    }
                    _ = try budget()
                    let mapOpening = phase == "ours/map-open" && !checkpoint
                    if let rawTitle = value["retained_map_title"] {
                        guard mapOpening, let title = rawTitle as? String, !title.isEmpty,
                              value["payload_url"] == nil, value["fixture_filename"] == nil else {
                            try reject("Unexpected retained map tab in acknowledgement")
                        }
                        retainedMapTitle = title
                    } else if mapOpening && environment["KIWIX_MAP_ALLOW_ARCHIVE_LINK"] != "1" {
                        try reject("Missing retained map tab and fallback is not authorized")
                    } else if environment["KIWIX_PLATFORM"] == "simulator" && !checkpoint {
                        guard let raw = environment["KIWIX_SIMULATOR_REQUESTS"],
                              let data = raw.data(using: .utf8),
                              let expected = try JSONSerialization.jsonObject(with: data) as? [String: String] else {
                            try reject("Missing authorized simulator requests")
                        }
                        if ["wiki-file", "map-file"].contains(name),
                           let filename = value["fixture_filename"] as? String,
                           expected[phase] == filename, value["payload_url"] == nil {
                            try selectSimulatorFixture(filename, request: name)
                        } else if ["wiki-reset", "map-reset", "map-open"].contains(name),
                                  let rawURL = value["payload_url"] as? String,
                                  expected[phase] == rawURL, value["fixture_filename"] == nil,
                                  let url = URL(string: rawURL), url.scheme == "zim" {
                            app.open(url)
                        } else {
                            try reject("Unauthorized simulator fixture or navigation request")
                        }
                        _ = try budget()
                    } else if value["payload_url"] != nil || value["fixture_filename"] != nil {
                        try reject("Unexpected fixture or URL in acknowledgement")
                    }
                    guard app.state == .runningForeground else {
                        try reject("Application left foreground before checkpoint acknowledgement")
                    }
                    if comparisonCheckpoint {
                        if role == "ours" {
                            try requireNoWorkbenchError(at: "\(name) acknowledgement")
                        }
                        _ = try budget()
                        logLine("KIWIX_CHECKPOINT_ACCEPTED \(phase) \(nonce)")
                    }
                    return
                }
            }
            Thread.sleep(forTimeInterval: min(1, try budget()))
        }
        try reject("Host acknowledgement deadline expired at \(phase)")
    }

    private func prepareOurWiki() throws {
        if environment["KIWIX_WIKI_MODE"] == "fresh" {
            try rendezvous("wiki-file", checkpoint: false)
            if environment["KIWIX_PLATFORM"] != "simulator" {
                guard let filename = environment["KIWIX_WIKI_FILENAME"] else {
                    try reject("Missing owned Wikipedia filename")
                }
                let heading = "Add \(filename) to your library?"
                _ = try one(app.webViews.descendants(matching: .staticText)
                    .matching(NSPredicate(format: "label == %@", heading)), heading)
                try capture("wiki-intake")
                try tap(button("Add to library"))
            }
        }
        try openWorkbenchLibrary()
        try openOurWikiHome()
    }

    private func followVerifiedWikiBack(from title: String) throws {
        logLine("KIWIX_STAGE \(scoped("verified reader Back to Wikipedia home"))")
        // A retained WebKit tab can lose its remote AX tree between queries.
        // Resolve one Back button in the selected reader's own toolbar, not
        // Back in the article and an unrelated shell button in a later snapshot.
        let control = app.webViews.otherElements.matching(identifier: "Reader navigation")
            .containing(.staticText, identifier: title)
            .containing(.button, identifier: "Open reader tabs")
            .children(matching: .button).matching(identifier: "Back")
        let stop = ProcessInfo.processInfo.systemUptime + min(30, try budget())
        while ProcessInfo.processInfo.systemUptime < stop {
            _ = try budget()
            let matches = control.allElementsBoundByAccessibilityElement
            if matches.count == 1 {
                _ = try budget()
                guard app.state == .runningForeground,
                      ProcessInfo.processInfo.systemUptime < stop else { break }
                matches[0].tap()
                return
            }
            let delay = min(0.25, stop - ProcessInfo.processInfo.systemUptime, try budget())
            if delay > 0 { Thread.sleep(forTimeInterval: delay) }
        }
        try reject("Missing unique Back button in the selected Wikipedia reader")
    }

    private func openOurWikiHome() throws {
        if let title = environment["KIWIX_WIKI_TAB_TITLE"] {
            try selectFixtureTab(title)
            if environment["KIWIX_OURS_WIKI_AT_HOME"] != "1" {
                if environment["KIWIX_OURS_WIKI_BACK_HOME"] == "1" {
                    try followVerifiedWikiBack(from: title)
                } else {
                    try readerNavigationControl().tap()
                    try tap(button("Archive home"))
                }
            }
        } else {
            try scrollToButton(environment["KIWIX_WIKI_OPEN_LABEL"] ?? "Open Wikipedia 100").tap()
        }
        try requireWikiHome()
    }

    private func selectNativeTab(_ title: String) throws {
        try tap(button("Tabs Manager"))
        let switcher = try one(app.navigationBars.matching(identifier: "Tabs"), "native tab switcher")
        // The pinned upstream tab sheet uses a SwiftUI List. Search its
        // native rows, not the suspended reader's remote accessibility tree.
        let row = app.collectionViews.buttons.matching(NSPredicate(format:
            "label == %@ OR identifier == %@", title, title))
        logLine("KIWIX_STAGE \(scoped("native tab row \(title)"))")
        // Save the sheet before querying it: XCTest can fail a test in the
        // accessibility call itself, without reaching reject().
        _ = try budget()
        let sheetImage = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        sheetImage.name = "\(scoped("native-tab-sheet"))-screen"
        sheetImage.lifetime = .deleteOnSuccess
        add(sheetImage)
        let stop = ProcessInfo.processInfo.systemUptime + min(30, try budget())
        var selected: XCUIElement?
        while ProcessInfo.processInfo.systemUptime < stop {
            _ = try budget()
            // Do not enumerate accessibility-bound elements inside an
            // XCTWaiter callback. The sheet can be visible while WebKit is
            // replacing the previously selected tab's remote AX elements.
            let matches = row.allElementsBoundByAccessibilityElement
            if matches.count == 1, usable(matches[0]), matches[0].isHittable {
                selected = matches[0]
                break
            }
            let delay = min(0.25, stop - ProcessInfo.processInfo.systemUptime, try budget())
            if delay > 0 { Thread.sleep(forTimeInterval: delay) }
        }
        guard let selected else { try reject("Expected exactly one hittable native tab row \(title)") }
        _ = try budget()
        selected.tap()
        // Switching tabs can dismiss the presenting BrowserTab's sheet.
        // Selecting the already-current tab leaves it open; only then use Done.
        if !switcher.waitForNonExistence(timeout: min(3, try budget())) {
            try one(switcher.buttons.matching(identifier: "Done"), "native tab switcher Done").tap()
            guard switcher.waitForNonExistence(timeout: min(10, try budget())) else {
                try reject("Native tab switcher did not dismiss")
            }
        }
    }

    private func nativeLibraryOpenedTab() -> XCUIElementQuery {
        app.tabBars.buttons.matching(NSPredicate(format: "label == %@", "Opened"))
    }

    private func nativeOpenedImportAction() -> XCUIElementQuery {
        app.navigationBars["Opened"].buttons.matching(NSPredicate(format: "label == %@", "Open..."))
    }

    private func openNativeLibrary() throws {
        if !nativeLibraryOpenedTab().firstMatch.exists {
            try tap(button("Library"))
        }
        let opened = try one(nativeLibraryOpenedTab(), "native Opened library tab", accepting: { $0.isHittable })
        if !opened.isSelected {
            _ = try budget()
            opened.tap()
        }
    }

    private func openNativeArchive(_ title: String) throws {
        let mainPage = "Open Main Page"
        let detail = app.navigationBars[title]
        let grid = app.navigationBars["Opened"]
        let query = app.buttons.matching(NSPredicate(format: "identifier == %@ OR label == %@", title, mainPage))
        let action = try one(query, "\(title) library card or main-page action", accepting: {
            $0.isHittable && ($0.label == mainPage ? detail.exists && detail.isHittable : grid.exists && grid.isHittable)
        })
        if action.label == mainPage {
            _ = try budget()
            action.tap()
        } else {
            // The import notification can push the same detail while the grid
            // reloads. Never tap through a pushed or transitioning detail.
            if action.isHittable && !(detail.exists && detail.isHittable) {
                _ = try budget()
                action.tap()
            }
            _ = try one(app.navigationBars.matching(identifier: title), "\(title) detail",
                        accepting: { $0.isHittable })
            try tap(button(mainPage))
        }
    }

    private func requireWikiHome() throws {
        // This link title is on the pinned Wikipedia 100 home grid. A WebView
        // can exist while the document is still loading or covered by a sheet.
        logLine("KIWIX_STAGE \(scoped("Wikipedia 100 home content"))")
        let card = app.webViews.staticTexts.matching(NSPredicate(format: "label == %@",
            "List of presidents of the United States")).firstMatch
        guard card.waitForExistence(timeout: min(30, try budget())) else {
            try reject("Wikipedia 100 home content did not load")
        }
    }

    private func requireNativeReaderUncovered() throws {
        _ = try budget()
        guard !nativeLibraryOpenedTab().firstMatch.exists else {
            try reject("Native Library still covers the reader")
        }
    }

    private func dismissNativeCategories(openedArchive: String? = nil) throws {
        let openedTabs = nativeLibraryOpenedTab()
        let library = openedTabs.firstMatch
        guard library.exists else { return }
        let categories = app.tabBars.buttons.matching(NSPredicate(format: "label == %@", "Categories"))
        if let archive = openedArchive {
            let opened = try one(openedTabs, "native Opened library tab", timeout: 8,
                                 accepting: { $0.isHittable })
            if opened.isSelected {
                // Opened's toolbar belongs to the outer stack and can stay
                // visible over a detail. The exact grid card must be hittable.
                let cards = app.buttons.matching(identifier: archive)
                let detailActions = app.buttons.matching(NSPredicate(format: "label == %@", "Open Main Page"))
                let isOpenedRoot = {
                    cards.count == 1 && cards.firstMatch.isHittable &&
                    !detailActions.allElementsBoundByAccessibilityElement.contains(where: self.usable)
                }
                let tab = try one(categories, "native Categories from Opened grid", timeout: 8,
                                  accepting: { $0.isHittable && !$0.isSelected && opened.isSelected && isOpenedRoot() })
                _ = try budget()
                guard isOpenedRoot(), tab.isHittable, opened.isSelected else {
                    try reject("Native Opened grid changed before switching Library tabs")
                }
                tab.tap()
            }
        }
        // LibraryTab's SheetContent provides Done on the Categories root.
        let done = app.navigationBars["Categories"].buttons.matching(NSPredicate(format: "label == %@", "Done"))
        let button = try one(done, "native Categories Done", timeout: 8, accepting: {
            $0.isHittable && (openedArchive == nil || (categories.count == 1 && categories.firstMatch.isSelected))
        })
        _ = try budget()
        button.tap()
        guard library.waitForNonExistence(timeout: min(8, try budget())) else {
            try reject("Native Library sheet did not dismiss")
        }
    }

    private func prepareNativeFixture(_ name: String) throws {
        let key = name == "wiki" ? "WIKI" : "MAP"
        let title = name == "wiki" ? "Wikipedia 100" : "Hawaii"
        let simulator = environment["KIWIX_PLATFORM"] == "simulator"
        let imports = environment["KIWIX_BASELINE_\(key)_IMPORT"] == "1"
        if imports {
            try rendezvous("\(name)-file", checkpoint: false)
            if simulator {
                try openNativeArchive(title)
            } else {
                try dismissNativeCategories()
            }
        } else if let tabTitle = environment["KIWIX_BASELINE_\(key)_TAB_TITLE"] {
            let reused = simulator && environment["KIWIX_REUSED_SIMULATOR_BASELINE"] == "1"
            try dismissNativeCategories(openedArchive: reused ? title : nil)
            try selectNativeTab(tabTitle)
            // Pinned upstream supports zim:// UUID main-page URLs through its
            // ordinary onOpenURL path, loading the selected tab, not injected state.
            try rendezvous("\(name)-reset", checkpoint: false)
        } else {
            try openNativeLibrary()
            try openNativeArchive(title)
        }
        if name == "wiki" {
            try requireWikiHome()
        }
        if !simulator {
            try dismissNativeCategories()
        }
        try requireNativeReaderUncovered()
    }

    private func typeAnimal(_ field: XCUIElement) throws {
        _ = try budget()
        let value = field.value as? String ?? ""
        if value == "Animal" {
            _ = try budget()
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: value.count))
        } else if !value.isEmpty && !["Search", "Search books", "Search your offline library"].contains(value) {
            try reject("Refuse to overwrite a non-benchmark query")
        }
        _ = try budget()
        field.typeText("Animal")
        guard field.value as? String == "Animal" else { try reject("Actual Animal keyboard input did not match") }
    }

    private func revealSearchControl(_ control: XCUIElement) throws -> XCUIElement {
        // The search drawer is independently scrollable. Swipe within its
        // visible column, above the keyboard, not on the underlying article.
        for attempt in 0...4 {
            _ = try budget()
            guard finiteGeometry(control), control.isEnabled else { break }
            let window = app.windows.firstMatch
            var viewport = window.frame
            if let keyboard = app.keyboards.allElementsBoundByAccessibilityElement.first(where: { finiteGeometry($0) && viewport.intersects($0.frame) }) {
                viewport.size.height = min(viewport.height, max(0, keyboard.frame.minY - viewport.minY))
            }
            let frame = control.frame
            let center = CGPoint(x: frame.midX, y: frame.midY)
            if viewport.contains(center), control.isHittable {
                return control
            }
            guard attempt < 4, viewport.height > 120, viewport.minX < center.x, center.x < viewport.maxX else { break }
            let origin = window.coordinate(withNormalizedOffset: .zero)
            let upper = origin.withOffset(CGVector(dx: center.x - viewport.minX, dy: viewport.height * 0.32))
            let lower = origin.withOffset(CGVector(dx: center.x - viewport.minX, dy: viewport.height * 0.80))
            if center.y < viewport.midY { upper.press(forDuration: 0.1, thenDragTo: lower) }
            else { lower.press(forDuration: 0.1, thenDragTo: upper) }
        }
        try reject("Search control did not become hittable above the keyboard")
    }

    // WebKit exposes a single disclosure, an aggregate of its label twice,
    // or both. If both exist, the underlying control must agree with its wrapper.
    private func searchSummaryIndex(_ labels: [String], allBooks: Bool) -> Int? {
        guard (1...2).contains(labels.count) else { return nil }
        var summary: String?
        var single: Int?
        var wrapper: Int?
        for (index, label) in labels.enumerated() {
            let parts = label.components(separatedBy: ", Search options")
            guard parts.count <= 2, let text = parts.first, text.hasPrefix("Search options"),
                  summary == nil || summary == text else { return nil }
            summary = text
            if parts.count == 1 {
                guard single == nil else { return nil }
                single = index
            } else {
                guard wrapper == nil, "Search options" + parts[1] == text else { return nil }
                wrapper = index
            }
        }
        guard !allBooks || summary?.contains("All available books") == true else { return nil }
        return single ?? wrapper
    }

    private func searchAnimal(_ role: String) throws {
        let result: () throws -> XCUIElement
        let timingPrefix = productRole.map { "\($0)_" } ?? ""
        if role == "ours" {
            try searchBooksControl().tap()
            // Both readers expose their selected scope in Search options. Never
            // let a retained current-book/custom scope change the measured query.
            let summaries = app.webViews.descendants(matching: .any).matching(NSPredicate(
                format: "(elementType == %d OR elementType == %d) AND label BEGINSWITH %@ AND (label CONTAINS %@ OR label MATCHES %@)",
                XCUIElement.ElementType.button.rawValue, XCUIElement.ElementType.disclosureTriangle.rawValue,
                "Search options", "All available books", #".*\b[0-9]+ selected books?\b.*"#))
            func scopeControl(_ stage: String, allBooks: Bool = false) throws -> XCUIElement {
                try one(summaries, stage, select: { matches in
                    self.searchSummaryIndex(matches.map(\.label), allBooks: allBooks).map { matches[$0] }
                })
            }
            let options = try scopeControl("reader search settings")
            if !options.label.contains("All available books") {
                let all = app.webViews.buttons.matching(NSPredicate(format: "label == %@", "Search all books"))
                let selected = app.webViews.descendants(matching: .any).matching(NSPredicate(
                    format: "(elementType == %d OR elementType == %d) AND label MATCHES %@",
                    XCUIElement.ElementType.button.rawValue, XCUIElement.ElementType.disclosureTriangle.rawValue,
                    "[0-9]+ selected books?"))
                if all.count == 1 {
                    // Current-book scope has a direct toggle above Search options.
                    try revealSearchControl(all.firstMatch).tap()
                } else {
                    if !selected.firstMatch.exists { try revealSearchControl(options).tap() }
                    let selectedScope = try one(selected, "selected search books")
                    let checkboxes = app.webViews.checkBoxes
                    if !checkboxes.matching(NSPredicate(format: "label CONTAINS %@", "Wikipedia 100")).firstMatch.exists {
                        try revealSearchControl(selectedScope).tap()
                    }
                    guard let pickerButton = all.allElementsBoundByAccessibilityElement.last(where: usable) else {
                        try reject("Missing all-books action in expanded scope picker")
                    }
                    try revealSearchControl(pickerButton).tap()
                    try revealSearchControl(options).tap()
                }
                _ = try scopeControl("all-books search scope", allBooks: true)
            }
            let fields = app.webViews.descendants(matching: .textField).matching(NSPredicate(format:
                "label == %@ OR placeholderValue == %@", "Search your offline library", "Search books"))
            let field = try one(fields, "offline article search field")
            _ = try budget()
            field.tap()
            switch environment["KIWIX_READER_SEARCH_GENERATION"] {
            case "submit":
                try typeAnimal(field)
                result = { try self.workbenchAnimalResult() }
                try timed("\(timingPrefix)search_tap_to_result_observation_seconds") {
                    try tap(button("Search"))
                    _ = try result()
                }
            case "live":
                result = { try self.workbenchAnimalResult() }
                try timed("\(timingPrefix)query_input_to_result_observation_seconds") {
                    try typeAnimal(field)
                    _ = try result()
                }
            default:
                try reject("Unreviewed Workbench search behavior")
            }
            // On device the native form accessory intercepts touches above both
            // its visible toolbar and the reported keyboard. Finish editing
            // before reacquiring the exact result; never submit or retry its tap.
            let keyboard = app.keyboards.firstMatch
            if keyboard.exists {
                guard field.value as? String == "Animal" else { try reject("Search field no longer contains Animal") }
                let toolbar = app.toolbars.matching(identifier: "Toolbar")
                    .containing(.button, identifier: "Previous").containing(.button, identifier: "Next")
                let done = try one(toolbar.buttons.matching(identifier: "Done"), "search keyboard Done",
                                   accepting: { $0.isHittable })
                done.tap()
                guard keyboard.waitForNonExistence(timeout: min(5, try budget())),
                      toolbar.firstMatch.waitForNonExistence(timeout: min(5, try budget())) else {
                    try reject("Search keyboard or form accessory did not withdraw")
                }
            }
        } else {
            try requireNativeReaderUncovered()
            let namedSearch = NSPredicate(format: "label == %@ OR placeholderValue == %@", "Search", "Search")
            let drawerFields = app.navigationBars.searchFields.matching(namedSearch)
            let drawer = drawerFields.firstMatch
            if !drawer.exists || !drawer.isHittable {
                _ = try budget()
                app.swipeDown() // One source-defined searchable navigation-drawer reveal.
            }
            let candidate = try one(drawerFields, "hittable native offline Search field",
                                    accepting: { $0.isHittable })
            _ = try budget()
            candidate.tap()
            // iOS 26 presents active search separately from its drawer and
            // uses a close icon. Wait for input readiness, not a Cancel label.
            let keyboard = app.keyboards.firstMatch
            let field = try one(app.searchFields.matching(namedSearch), "active native offline Search field",
                            timeout: 8, accepting: { $0.isHittable && ($0.hasFocus || keyboard.exists) })
            result = { try self.animalResult(after: field) }
            let recentHeader = app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", "Recent Search"))
            let fieldValue = field.value as? String ?? ""
            // Use the native recent-search action only from the empty search sidebar.
            // It updates the same query without XCTest's keyboard event and idle wait.
            let recent = (fieldValue.isEmpty || fieldValue == "Search") && recentHeader.firstMatch.exists
                ? app.buttons.matching(NSPredicate(format: "label == %@", "Animal"))
                    .allElementsBoundByAccessibilityElement.filter { $0.isHittable && usable($0) }
                : []
            guard recent.count <= 1 else { try reject("Ambiguous recent Animal search") }
            if let entry = recent.first {
                try timed("baseline_recent_search_tap_to_result_observation_seconds") {
                    logLine("KIWIX_STAGE \(scoped("tap recent Animal search"))")
                    try tap(entry)
                    _ = try one(app.searchFields.matching(namedSearch), "Animal query with recent searches dismissed",
                                timeout: 8, accepting: {
                        $0.value as? String == "Animal" && !recentHeader.firstMatch.exists
                    })
                    _ = try result()
                }
            } else {
                try timed("baseline_query_input_to_result_observation_seconds") {
                    logLine("KIWIX_STAGE \(scoped("type Animal in native search"))")
                    try typeAnimal(field)
                    _ = try result()
                }
            }
        }
        let target = try result()
        if role == "ours" { _ = try revealSearchControl(target) }
        try capture("animal-results")
        try timed("\(timingPrefix)result_tap_to_body_observation_seconds") {
            try tap(target)
            let view = try visibleArchiveWebView(containing: "Animal")
            // Reading text is not tapping a control: repeated words and
            // non-hit-testable heading children are legitimate article content.
            try text("Animal", in: view, exact: true)
            // Bold/link boundaries split the real introduction into AX nodes.
            try text("are multicellular,", in: view)
            try text("organisms belonging to the biological kingdom", in: view)
        }
        if role == "ours" { try requireNoWorkbenchError(at: "Animal article") }
    }

    private func saveOwnedArchiveCopy(_ filename: String, phase: String, timeout: TimeInterval = 30) throws {
        let intake = app.otherElements.matching(NSPredicate(
            format: "label == %@", "Add \(filename) to your library?, web dialog"))
        let dialog = try one(intake, "exact owned intake dialog for \(filename)", timeout: timeout)
        try capture(phase)
        let storageName = NSPredicate(format: "label == %@", "Storage options")
        try one(dialog.buttons.matching(storageName), "owned intake Storage options leaf",
                accepting: { $0.buttons.matching(storageName).count == 0 }).tap()
        // A developer file URL is not authority to retain the original.
        try one(dialog.buttons.matching(NSPredicate(format: "label == %@", "Save a copy in Kiwix")),
                "Save a copy in Kiwix for \(filename)").tap()
        guard dialog.waitForNonExistence(timeout: min(35, try budget())) else {
            try reject("Managed intake did not finish for \(filename)")
        }
    }

    /// Returns true when the archive link already opened the pinned main page.
    private func openPinnedHawaii() throws -> Bool {
        if environment["KIWIX_MAP_MODE"] == "fresh" {
            let web = app.webViews
            let actions = web.buttons.matching(NSPredicate(format: "label == %@", "Library actions"))
            let progress = web.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Importing archives"))
            // Dismissing Files or the copy sheet is earlier than the import
            // continuation's final refresh and switch to the Library pane.
            _ = try one(actions, "Library after managed map import", timeout: 35,
                        accepting: { _ in !progress.firstMatch.exists })
        }
        try rendezvous("map-open", checkpoint: false)
        if let title = retainedMapTitle {
            try selectFixtureTab(title)
            return false
        }
        return true
    }

    private func prepareOurMap() throws {
        if environment["KIWIX_MAP_MODE"] == "fresh" {
            try rendezvous("map-file", checkpoint: false)
            if environment["KIWIX_PLATFORM"] != "simulator" {
                guard let filename = environment["KIWIX_MAP_FILENAME"] else { try reject("Missing owned map filename") }
                try saveOwnedArchiveCopy(filename, phase: "map-intake")
            }
        }
        try openWorkbenchLibrary()
        if environment["KIWIX_MAP_RENDEZVOUS"] == "1" {
            if try openPinnedHawaii() { return }
        } else {
            try tap(button("Open Hawaii"))
        }
        try readerNavigationControl().tap()
        try tap(button("Archive home"))
    }

    private func interactWithMap(_ role: String) throws {
        let map = try archiveWebView()
        try text("Hawaii", in: map)
        _ = try one(map.links.matching(NSPredicate(format: "label CONTAINS %@", "OpenStreetMap")),
                    "actual OpenStreetMap attribution")
        // Reloading the archive restores its persisted camera. Its own Home
        // action establishes the same configured center/zoom for every run.
        try one(map.buttons.matching(NSPredicate(format: "label == %@", "Show the whole map")),
                "archive map Home").tap()
        Thread.sleep(forTimeInterval: min(1, try budget())) // Archive's camera animation is 800 ms.
        try capture("map-home")
        try one(map.buttons.matching(NSPredicate(format: "label == %@", "Zoom in")), "archive map Zoom in").tap()
        Thread.sleep(forTimeInterval: min(0.75, try budget()))
        try capture("map-zoom")
        // Lift the southern islands into view after zoom, rather than moving
        // horizontally across empty ocean in the native reader's taller canvas.
        let start = map.coordinate(withNormalizedOffset: CGVector(dx: 0.65, dy: 0.75))
        let finish = map.coordinate(withNormalizedOffset: CGVector(dx: 0.35, dy: 0.20))
        _ = try budget()
        start.press(forDuration: 0.15, thenDragTo: finish)
        Thread.sleep(forTimeInterval: min(0.75, try budget()))
        try capture("map-pan")
    }

    private func comparison() throws {
        guard let order = environment["KIWIX_ORDER"], ["AB", "BA"].contains(order),
              let scope = environment["KIWIX_COMPARISON_SCOPE"], ["all", "wikipedia", "hawaii"].contains(scope) else {
            try reject("Unknown paired comparison order or scope")
        }
        let roles = order == "AB" ? ["ours", "baseline"] : ["baseline", "ours"]
        if scope != "hawaii" {
            // Both Wiki-home checkpoints precede either product's search control.
            for role in roles {
                try activateProduct(role)
                if role == "ours" {
                    try prepareOurWiki()
                } else {
                    try prepareNativeFixture("wiki")
                }
                _ = try budget()
                guard app.alerts.count == 0 else { try reject("Unexpected alert at Wiki-home checkpoint") }
                try rendezvous("wiki-home", checkpoint: true)
            }
            for role in roles {
                try activateProduct(role)
                try searchAnimal(role)
                try rendezvous("animal-body", checkpoint: true)
            }
        }
        if scope != "wikipedia" {
            for role in roles {
                try activateProduct(role)
                if role == "ours" { try prepareOurMap() } else { try prepareNativeFixture("map") }
                try interactWithMap(role)
                try rendezvous("map", checkpoint: true)
            }
        }
        productRole = nil
        try capture("complete")
    }

    func testLaunch() throws {
        guard environment["KIWIX_MODE"] == "launch" else {
            try reject("Launch-only test requires its prepared launch workload")
        }
        _ = try budget()
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Application did not become foreground")
        }
        _ = try one(app.webViews, "visible application WebView", accepting: {
            $0.descendants(matching: .webView).count == 0
        })
        guard app.state == .runningForeground else {
            try reject("Application left the foreground before launch capture")
        }
        try capture("launch-complete")
    }

    /// Exercise the shipped shell without fixtures: Library actions, Settings
    /// grouping/status, and the Nearby controls. This is a layout/interaction
    /// smoke, not archive readability or transfer acceptance.
    func testUiSmoke() throws {
        guard environment["KIWIX_MODE"] == "launch" else {
            try reject("UI smoke requires its prepared launch workload")
        }
        XCUIDevice.shared.orientation = .portrait
        _ = try budget()
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Application did not become foreground")
        }
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        try dismissStaleJoinPrompts(springboard: springboard)

        try openWorkbenchLibrary()
        try capture("library")
        let details = app.buttons.matching(NSPredicate(format:
            "label BEGINSWITH %@", "Details and actions for"))
        try tap(try firstVisible(details, "book details action", timeout: 10))
        try capture("library-details")
        try tap(button("Close"))

        try tap(button("Settings"))
        _ = try firstVisible(app.staticTexts.matching(NSPredicate(format:
            "label == %@ OR label == %@", "Changes are saved automatically.", "Preferences saved")),
            "autosave status", timeout: 10)
        try capture("settings")
        _ = try scrollIntoVisibleArea(app.staticTexts["Sharing & devices"].firstMatch, maxSwipes: 12)
        try capture("settings-sharing")

        try tap(button("Nearby"))
        let stopFinding = app.buttons.matching(NSPredicate(format:
            "label == %@ OR identifier == %@", "Stop finding", "Stop finding"))
        let promptDeadline = Date().addingTimeInterval(15)
        var stopFindingReady = false
        while Date() < promptDeadline {
            try allowNearbyPrompts()
            let matches = stopFinding.allElementsBoundByAccessibilityElement.filter { usable($0) }
            if matches.count > 1 { try reject("Stop finding is ambiguous") }
            if matches.count == 1 { stopFindingReady = true; break }
            Thread.sleep(forTimeInterval: min(0.3, try budget()))
        }
        guard stopFindingReady else { try reject("Stop finding did not become available") }
        try allowNearbyPrompts()
        for owner in [app!, springboard] {
            for alert in owner.alerts.allElementsBoundByAccessibilityElement {
                let message = alert.label + " " + alert.staticTexts.allElementsBoundByAccessibilityElement.map(\.label).joined(separator: " ")
                if message.localizedCaseInsensitiveContains("Kiwix") {
                    try reject("Nearby permission alert remains")
                }
            }
        }
        _ = try one(app.staticTexts.matching(NSPredicate(format:
            "label == %@", "Receive from a nearby device")), "Nearby receive heading", timeout: 10)
        try capture("nearby")
        _ = try scrollIntoVisibleArea(try scrollToButton("Stop all"), maxSwipes: 8)
        try capture("nearby-stop-all")
        try capture("complete")
    }

    /// Exercise an existing Hawaii map and the Downloads surface without
    /// staging fixtures or changing archives.
    func testContentSmoke() throws {
        guard environment["KIWIX_MODE"] == "launch" else {
            try reject("Content smoke requires its prepared launch workload")
        }
        XCUIDevice.shared.orientation = .portrait
        _ = try budget()
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Application did not become foreground")
        }
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        try dismissStaleJoinPrompts(springboard: springboard)

        try tap(button("Maps"))
        _ = try one(app.staticTexts.matching(NSPredicate(format:
            "label == %@", "Browse map areas")), "Maps heading", timeout: 15)
        let mapRegion = app.buttons.matching(NSPredicate(format:
            "label == %@", "Get map")).firstMatch
        let mapError = app.staticTexts.matching(NSPredicate(format:
            "label CONTAINS[c] %@ OR label CONTAINS[c] %@",
            "session has expired", "Browsing session expired")).firstMatch
        if !mapRegion.waitForExistence(timeout: min(20, try budget())) {
            if mapError.exists { try reject("Maps catalog still reports a session error") }
            logLine("KIWIX_MAP_CATALOG_OFFLINE continuing with offline map coverage")
        } else if mapError.exists {
            try reject("Maps catalog still reports a session error")
        }
        try capture("maps-catalog")

        try openWorkbenchLibrary()
        try scrollToButton("Open Hawaii").tap()
        let map = try archiveWebView()
        try readerNavigationControl().tap()
        try tap(button("Archive home"))
        try text("Hawaii", in: map)
        let attribution = map.links.matching(NSPredicate(format: "label CONTAINS %@", "OpenStreetMap"))
        _ = try one(attribution, "actual OpenStreetMap attribution")
        try one(map.buttons.matching(NSPredicate(format: "label == %@", "Show the whole map")),
                "archive map Home").tap()
        try capture("map-home")
        let zoom = map.buttons.matching(NSPredicate(format:
            "label == %@ OR identifier == %@", "Zoom in", "Zoom in"))
        try one(zoom, "archive map Zoom in").tap()
        Thread.sleep(forTimeInterval: min(0.75, try budget()))
        try capture("map-zoom")

        try tap(button("Downloads"))
        _ = try one(app.staticTexts.matching(NSPredicate(format:
            "label == %@", "Downloads")), "Downloads heading", timeout: 10)
        try capture("downloads")
        try capture("complete")
    }

    func testAcceptanceWindow() throws {
        if environment["KIWIX_MODE"] == "comparison" {
            try comparison()
            return
        }
        try timed("activation_to_library_button_observation_seconds") {
            app.activate()
            guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
                try reject("Application did not become foreground")
            }
            try openWorkbenchLibrary()
            if environment["KIWIX_WIKI_TAB_TITLE"] == nil {
                // Observation is an existence check: the fixture card can be
                // below the fold, and scrolling is not part of this timing.
                let label = environment["KIWIX_WIKI_OPEN_LABEL"] ?? "Open Wikipedia 100"
                let query = app.buttons.matching(NSPredicate(format:
                    "label == %@ OR identifier == %@", label, label))
                let exists = XCTNSPredicateExpectation(predicate:
                    NSPredicate(format: "exists == true"), object: query.firstMatch)
                guard XCTWaiter.wait(for: [exists], timeout: min(30, try budget())) == .completed else {
                    try reject("Expected \(label) in the library")
                }
            }
        }
        try capture("library")
        try openOurWikiHome()
        try capture("wiki-open")
        try searchAnimal("ours")
        // Compact reading chrome probe. XCTest gestures on a web view can be
        // delivered as accessibility scrolls with no DOM touch events, and the
        // feature deliberately requires a genuine touch, so this records the
        // outcome instead of failing the window. The host log carries the
        // verdict; the screenshots show the actual chrome state.
        let panning = try archiveWebView()
        // The WebView's accessibility frame can stay full-window even when the
        // toolbar is removed, so the observable is the shell navigation, which
        // becomes inert and leaves the accessibility tree while controls hide.
        let library = workbenchLibraryButtons().firstMatch
        let shellBefore = library.exists
        panning.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.8))
            .press(forDuration: 0.05,
                   thenDragTo: panning.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.2)))
        var hid = false
        let hideDeadline = Date().addingTimeInterval(6)
        while Date() < hideDeadline {
            if !library.exists { hid = true; break }
            Thread.sleep(forTimeInterval: min(0.1, try budget()))
        }
        print("KIWIX_PAN_PROBE hidden=\(hid) shellBefore=\(shellBefore)")
        fflush(stdout)
        try capture(hid ? "reading-pan-hidden" : "reading-pan-probe")
        if hid {
            panning.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.2))
                .press(forDuration: 0.05,
                       thenDragTo: panning.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.8)))
            let showDeadline = Date().addingTimeInterval(6)
            while Date() < showDeadline {
                if library.exists { break }
                Thread.sleep(forTimeInterval: min(0.1, try budget()))
            }
            print("KIWIX_PAN_PROBE restored=\(library.exists)")
            fflush(stdout)
        }
        try capture("reading-pan-restored")
        try capture("wiki-body")
        // Host captures memory and delivers the already-staged unique file URL.
        // This is an expected handoff wait, never an UI retry/debug loop.
        if let mode = environment["KIWIX_MAP_MODE"] {
            if mode == "fresh" {
                guard let filename = environment["KIWIX_MAP_FILENAME"] else {
                    try reject("Fresh map admission is missing its owned filename")
                }
                try saveOwnedArchiveCopy(filename, phase: "map-intake", timeout: 40)
            }
            try openWorkbenchLibrary()
            let opensMainPage: Bool
            if environment["KIWIX_MAP_RENDEZVOUS"] == "1" {
                opensMainPage = try openPinnedHawaii()
            } else {
                try tap(button("Open Hawaii"))
                opensMainPage = false
            }
            if !opensMainPage {
                try readerNavigationControl().tap()
                try tap(button("Archive home"))
            }
            // Require actual archive semantics, not a canvas size or a tab title.
            let map = try archiveWebView()
            try text("Hawaii", in: map)
            let attribution = map.links.matching(NSPredicate(format: "label CONTAINS %@", "OpenStreetMap"))
            _ = try one(attribution, "actual OpenStreetMap attribution")
            try one(map.buttons.matching(NSPredicate(format: "label == %@", "Show the whole map")),
                    "archive map Home").tap()
            Thread.sleep(forTimeInterval: min(1, try budget()))
            try capture("map-home")
            let zoom = map.buttons.matching(NSPredicate(format:
                "label == %@ OR identifier == %@", "Zoom in", "Zoom in"))
            try one(zoom, "archive map Zoom in").tap()
            Thread.sleep(forTimeInterval: min(0.75, try budget())) // Bounded settle, not a latency sample.
            try capture("map-zoom")
            // Relative gesture in actual semantically identified archive WebView.
            // Screenshots require human inspection of real tiles/changed geography.
            let start = map.coordinate(withNormalizedOffset: CGVector(dx: 0.65, dy: 0.75))
            let finish = map.coordinate(withNormalizedOffset: CGVector(dx: 0.35, dy: 0.20))
            _ = try budget()
            start.press(forDuration: 0.15, thenDragTo: finish)
            Thread.sleep(forTimeInterval: min(0.75, try budget()))
            try capture("map-pan")
        }
        // Never close existing or newly created reader tabs, delete archives, or reset settings.
        try capture("complete")
    }


    /// Prove a real Nearby transfer, import and readable archive, not a visible
    /// Browse button. The host selects an archive absent from this receiver.
    func testNearby() throws {
        guard let fileName = environment["KIWIX_NEARBY_FILE_NAME"], !fileName.isEmpty,
              let title = environment["KIWIX_NEARBY_TITLE"], !title.isEmpty else {
            try reject("Nearby acceptance requires an exact source file name and archive title")
        }
        let expectedText = environment["KIWIX_NEARBY_EXPECTED_TEXT"] ?? title
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let promptOwners: [XCUIApplication] = [springboard, app]
        var joinStillVisible = false
        var selectedSender = false
        func handlePrompts() throws {
            var sawJoin = false
            for owner in promptOwners {
                for alert in owner.alerts.allElementsBoundByAccessibilityElement {
                    let message = alert.label + " " + alert.staticTexts.allElementsBoundByAccessibilityElement.map(\.label).joined(separator: " ")
                    if message.localizedCaseInsensitiveContains("Unable to join") {
                        try reject("iOS could not join the sender's network")
                    }
                    let join = alert.buttons["Join"]
                    if join.exists && join.isHittable {
                        if appleLAN { try reject("Apple LAN flow refuses temporary-hotspot Wi-Fi Join") }
                        if !selectedSender { try reject("An unrelated Wi-Fi Join prompt was already open before selecting the sender") }
                        sawJoin = true
                        if !joinStillVisible {
                            joinStillVisible = true
                            join.tap()
                        }
                        break
                    }
                    if message.localizedCaseInsensitiveContains("Kiwix") {
                        let actions = message.localizedCaseInsensitiveContains("Bluetooth")
                            ? ["OK", "Allow"] : ["Allow", "Allow While Using App", "Allow Once"]
                        for label in actions {
                            let allow = alert.buttons[label]
                            if allow.exists && allow.isHittable { allow.tap(); break }
                        }
                    }
                }
            }
            if !sawJoin { joinStillVisible = false }
        }
        app.launchEnvironment["KIWIX_NEARBY_DEBUG"] = "1"
        app.launch()
        try dismissStaleJoinPrompts(springboard: XCUIApplication(bundleIdentifier: "com.apple.springboard"))
        try prepareNearbyNetwork()
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Application did not become foreground")
        }
        try handlePrompts()
        try tap(button("Nearby"))
        let find = app.buttons.matching(NSPredicate(format: "label == 'Find nearby'"))
        if find.count == 1, usable(find.firstMatch) { find.firstMatch.tap() }
        let choose = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Choose'"))
        let expectedPeer = environment["KIWIX_NEARBY_PEER"] ?? "Android"
        let candidates = choose.matching(NSPredicate(format: "label CONTAINS[c] %@", expectedPeer))
        // The paired sender may still be staging/publishing; bound by the
        // window but leave room for the catalog and download.
        let discoveryDeadline = Date().addingTimeInterval(min(180, max(10, try budget() - 30)))
        var selected: XCUIElement?
        while Date() < discoveryDeadline {
            try handlePrompts()
            let matches = candidates.allElementsBoundByAccessibilityElement.filter { usable($0) }
            if matches.count > 1 { try reject("Nearby sender \(expectedPeer) is ambiguous") }
            if let candidate = matches.first { selected = candidate; break }
            Thread.sleep(forTimeInterval: min(0.5, try budget()))
        }
        guard let peer = selected else { try reject("Expected Nearby sender \(expectedPeer) did not appear") }
        try capture("nearby-found")
        selectedSender = true
        peer.tap()


        let filters = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Find archives"))
        let failures = app.staticTexts.matching(NSPredicate(format:
            "label CONTAINS[c] 'stopped responding' OR label CONTAINS[c] 'no longer nearby' OR label CONTAINS[c] 'BLE_' OR label CONTAINS[c] 'JOIN_'"))
        let catalogDeadline = Date().addingTimeInterval(min(150, try budget()))
        var catalogReady = false
        while Date() < catalogDeadline {
            try handlePrompts()
            if failures.count > 0 { try reject("Nearby connection failed: \(failures.firstMatch.label)") }
            catalogReady = filters.allElementsBoundByAccessibilityElement.contains {
                ($0.elementType == .textField || $0.elementType == .searchField) && usable($0)
            }
            if catalogReady { break }
            Thread.sleep(forTimeInterval: min(0.5, try budget()))
        }
        guard catalogReady else { try reject("Nearby did not load a shared-library catalog") }
        try capture("nearby-catalog")
        let filter = try one(filters, "shared-library archive filter", accepting: {
            $0.elementType == .textField || $0.elementType == .searchField
        })
        filter.tap()
        if let value = filter.value as? String, !value.isEmpty, value != "Find archives" {
            filter.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: value.count))
        }
        filter.typeText(fileName)
        let done = app.toolbars.buttons["Done"]
        if done.exists && usable(done) { done.tap() }
        let download = try scrollToButton("Download")
        let started = ProcessInfo.processInfo.systemUptime
        download.tap()
        let closes = app.buttons.matching(NSPredicate(format: "label == %@", "Close")).allElementsBoundByAccessibilityElement
        if let footer = closes.last, usable(footer) { footer.tap() }
        try tap(button("Downloads"))
        let cardQuery = try nearbyDownloadCard(fileName)
        logLine("KIWIX_STAGE started Nearby download \(title)")
        let completionDeadline = Date().addingTimeInterval(min(140, try budget() - 15))
        var opened: XCUIElement?
        var nextProgress = ProcessInfo.processInfo.systemUptime
        while Date() < completionDeadline {
            try handlePrompts()
            // SwipeRow remounts on every progress update. Query descendants
            // through the card query, never through a previously bound card,
            // or XCUITest can resolve a retired accessibility identity.
            if cardQuery.count > 1 { try reject("Selected Nearby filename has duplicate download cards") }
            guard cardQuery.count == 1 else {
                Thread.sleep(forTimeInterval: min(0.5, try budget()))
                continue
            }
            // Progress text ("8 minutes remaining") changes between separate
            // bindings. Read every volatile label from one immutable snapshot.
            guard let cardSnapshot = try? cardQuery.firstMatch.snapshot() else {
                Thread.sleep(forTimeInterval: min(0.5, try budget()))
                continue
            }
            let states = snapshotLabels(cardSnapshot)
            let stopped = states.contains { ["Failed", "Paused", "Cancelled", "Unavailable"].contains($0) }
            let recoveryLabels = ["Resume \(fileName)", "Retry archive import", "Review low storage warning"]
            if stopped || states.contains(where: recoveryLabels.contains) {
                try reject("Selected Nearby download failed: \(states.joined(separator: " | "))")
            }
            if states.contains("Open \(title)") {
                let completed = cardQuery.buttons.matching(NSPredicate(format: "label == %@", "Open \(title)"))
                if completed.count == 1 {
                    if usable(completed.firstMatch) { opened = completed.firstMatch; break }
                    cardQuery.firstMatch.swipeUp()
                }
            }
            if ProcessInfo.processInfo.systemUptime >= nextProgress {
                logLine("KIWIX_NEARBY_PROGRESS \(states.joined(separator: " | "))")
                let image = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
                image.name = "nearby-download-progress"
                image.lifetime = .keepAlways
                add(image)
                nextProgress = ProcessInfo.processInfo.systemUptime + 15
            }
            Thread.sleep(forTimeInterval: min(0.5, try budget()))
        }
        guard let open = opened else { try reject("Selected Nearby archive did not finish download and managed import within its UI action bound") }
        logLine("KIWIX_TIMING nearby_completion_seconds \(ProcessInfo.processInfo.systemUptime - started)")
        try capture("nearby-completed")
        open.tap()
        let article = try visibleArchiveWebView(containing: expectedText)
        try text(expectedText, in: article)
        try capture("nearby-readable")
    }

    /// Retire only this receiver's discovery and host-authorized new download.
    /// The host separately proves journal UUID/offer ownership and preservation.
    func testNearbyRetire() throws {
        guard environment["KIWIX_NEARBY_RETIRE"] == "1", appleLAN,
              let fileName = environment["KIWIX_NEARBY_FILE_NAME"], !fileName.isEmpty,
              !fileName.contains("/"), !fileName.contains("\\"),
              let peer = environment["KIWIX_NEARBY_PEER"], !peer.isEmpty,
              let title = environment["KIWIX_NEARBY_TITLE"], !title.isEmpty,
              let jobID = environment["KIWIX_NEARBY_RETIRE_JOB_ID"],
              jobID.isEmpty || UUID(uuidString: jobID) != nil,
              let nonce = environment["KIWIX_CHECKPOINT_NONCE"],
              nonce.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else {
            try reject("Missing exact authorized receiver retirement")
        }
        productRole = "ours"
        // activate() may launch a stopped application; refuse that transition.
        guard app.state != .notRunning, app.state != .unknown else {
            try reject("Receiver retirement will not relaunch a stopped application")
        }
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(10, try budget())) else {
            try reject("Receiver did not become foreground for scoped retirement")
        }
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        guard app.alerts.count == 0, springboard.alerts.count == 0 else {
            try reject("Receiver retirement refuses unexpected system alerts")
        }
        let dialogs = app.otherElements.matching(NSPredicate(format: "label ENDSWITH %@", ", web dialog"))
        let catalog = app.otherElements.matching(NSPredicate(format: "label == %@", peer + ", web dialog"))
        if dialogs.count > 0 {
            guard dialogs.count == 1, catalog.count == 1 else {
                try reject("Receiver retirement found an unowned or ambiguous dialog")
            }
            try one(catalog.buttons.matching(NSPredicate(format: "label == %@", "Close")),
                    "Close within the exact owned source catalog", timeout: 5).tap()
        }
        try tap(button("Nearby"))
        let stop = app.buttons.matching(NSPredicate(format: "label == %@", "Stop finding"))
        let find = app.buttons.matching(NSPredicate(format: "label == %@", "Find nearby"))
        guard stop.count <= 1, find.count <= 1 else {
            try reject("Receiver discovery controls are ambiguous")
        }
        if stop.count == 1 {
            try one(stop, "owned receiver Stop finding", timeout: 5).tap()
        }
        _ = try one(find, "receiver discovery is off", timeout: 10)
        guard stop.count == 0 else { try reject("Receiver discovery did not retire") }
        try tap(button("Downloads"))
        let cards = app.otherElements.matching(NSPredicate(format: "label == %@", fileName + ", article"))
        if jobID.isEmpty {
            guard cards.count == 0 else {
                try reject("Receiver retirement found a download without host job authorization")
            }
        } else {
            let card = try nearbyDownloadCard(fileName)
            var cancellationRequested = false
            var detailsOpened = false
            while true {
                _ = try budget()
                guard card.count == 1 else {
                    try reject("Authorized receiver download card is missing or ambiguous")
                }
                let labels = snapshotLabels(try card.firstMatch.snapshot())
                let terminal = labels.contains { ["Completed", "Cancelled", "Failed"].contains($0) }
                if terminal {
                    let drained = card.buttons.matching(NSPredicate(format: "label == %@", "Delete download"))
                    guard drained.count <= 1 else { try reject("Ambiguous owned terminal download control") }
                    if drained.count == 1, drained.firstMatch.isEnabled {
                        // Observe only. Enabled means cancel_download's await
                        // and finally completed, not merely a durable status write.
                        if labels.contains("Cancelled") {
                            guard cancellationRequested else {
                                try reject("Receiver job was already cancelled without this invocation's command-drain proof")
                            }
                            logLine("KIWIX_RECEIVER_CANCELLED \(nonce)")
                        }
                        break
                    }
                    if drained.count == 0, !detailsOpened {
                        try one(card.descendants(matching: .any).matching(NSPredicate(
                            format: "label == %@", "Details for \(fileName)")),
                            "owned receiver download details", timeout: 5, accepting: {
                                $0.elementType == .button || $0.elementType == .disclosureTriangle
                            }).tap()
                        detailsOpened = true
                    }
                } else if !cancellationRequested {
                    let action = "Cancel \(fileName)"
                    try one(card.buttons.matching(NSPredicate(format: "label == %@", action)),
                            "Cancel within the exact authorized receiver card", timeout: 5).tap()
                    let confirmation = app.otherElements.matching(NSPredicate(
                        format: "label == %@", action + ", web dialog"))
                    _ = try one(confirmation, "exact owned download cancellation dialog", timeout: 5)
                    guard dialogs.count == 1 else { try reject("Ambiguous receiver cancellation dialog") }
                    _ = try one(confirmation.staticTexts.matching(NSPredicate(
                        format: "label == %@", "Cancel the download of “\(fileName)”?")),
                        "exact owned download cancellation question", timeout: 5)
                    try one(confirmation.buttons.matching(NSPredicate(format: "label == %@", action)),
                            "Confirm cancellation of only the authorized receiver job", timeout: 5).tap()
                    cancellationRequested = true
                }
                Thread.sleep(forTimeInterval: min(0.25, try budget()))
            }
        }
        guard dialogs.count == 0, app.alerts.count == 0, springboard.alerts.count == 0 else {
            try reject("Receiver retirement left an unexpected dialog or alert")
        }
        try capture("receiver-retired")
        logLine("KIWIX_RECEIVER_RETIRED \(nonce)")
        productRole = nil
    }

    /// Flatten one accessibility snapshot without issuing further live queries;
    /// progress labels can otherwise disappear between separate bindings.
    private func snapshotLabels(_ snapshot: XCUIElementSnapshot) -> [String] {
        var labels: [String] = []
        var pending: [XCUIElementSnapshot] = [snapshot]
        while let node = pending.popLast() {
            if !node.label.isEmpty { labels.append(node.label) }
            pending.append(contentsOf: node.children)
        }
        return labels
    }

    private func nearbyDownloadCard(_ filename: String) throws -> XCUIElementQuery {
        // The bare filename labels a heading; its article wrapper owns the
        // status and Open button in the observed physical WebKit hierarchy.
        // Return the query, never a bound card: SwipeRow remounts on progress
        // updates, so a retained element can become a retired identity.
        let query = app.otherElements.matching(NSPredicate(format: "label == %@", filename + ", article"))
        for _ in 0..<10 {
            let cards = query.allElementsBoundByAccessibilityElement
            if cards.count > 1 { try reject("Ambiguous download cards for \(filename)") }
            if let card = cards.first, usable(card) { return query }
            app.swipeUp()
            _ = try budget()
        }
        _ = try one(query, "exact Nearby download card \(filename)", timeout: 10)
        return query
    }

    /// Clear only preexisting system status before any request in this run.
    /// New association failures still abort in handlePrompts; never retry Join.
    private func dismissStaleJoinPrompts(springboard: XCUIApplication) throws {
        for host in [app, springboard].compactMap({ $0 }) {
            for alert in host.alerts.allElementsBoundByAccessibilityElement {
                _ = try budget()
                let text = ([alert.label] + alert.staticTexts.allElementsBoundByAccessibilityElement.map { $0.label })
                    .joined(separator: " ")
                if text.hasPrefix("Unable to join the network") {
                    let ok = alert.buttons.matching(NSPredicate(format: "label == %@", "OK"))
                    guard ok.count == 1, usable(ok.firstMatch) else {
                        try reject("Preexisting Wi-Fi failure has no exact OK control")
                    }
                    try capture("preexisting-join-failure")
                    logLine("KIWIX_PREEXISTING_JOIN_FAILURE acknowledged before peer selection")
                    ok.firstMatch.tap()
                } else if text.contains("Kiwix"), text.contains("Wants to Join") {
                    let cancel = alert.buttons.matching(NSPredicate(format: "label == %@", "Cancel"))
                    guard cancel.count == 1, usable(cancel.firstMatch) else {
                        try reject("Preexisting Kiwix Join request has no exact Cancel control")
                    }
                    cancel.firstMatch.tap()
                } else {
                    continue
                }
                Thread.sleep(forTimeInterval: min(0.5, try budget()))
            }
        }
    }

    /// Start without a router, but leave the Wi-Fi radio available for the
    /// app-configured peer network. Control Center disconnects without forgetting
    /// saved networks or disabling Wi-Fi as the Settings switch would.
    /// Control Center layouts differ across user customization and OS builds;
    /// accept the exact identifier or the unique Wi-Fi-labelled toggle tile.
    private func controlCenterWiFi(_ springboard: XCUIApplication) throws -> XCUIElement {
        let deadline = Date().addingTimeInterval(min(10, try budget()))
        while Date() < deadline {
            let exact = springboard.buttons.matching(identifier: "wifi-button")
            if exact.count == 1 { return exact.firstMatch }
            let labelled = springboard.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "Wi-Fi"))
            let tiles = labelled.allElementsBoundByAccessibilityElement.filter {
                self.usable($0) && !$0.identifier.contains("-round")
            }
            if tiles.count == 1 { return tiles[0] }
            Thread.sleep(forTimeInterval: 0.25)
        }
        try reject("No visible Control Center Wi-Fi tile")
    }

    private func prepareRouterlessNetwork() throws {
        if ProcessInfo.processInfo.environment["KIWIX_SKIP_NETWORK_PRECONDITION"] == "1" {
            logLine("KIWIX_NETWORK_PRECONDITION skipped")
            return
        }
        _ = try budget()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: min(0.5, try budget()))
        for alert in springboard.alerts.allElementsBoundByAccessibilityElement {
            let joinTitle = alert.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Wants to Join Wi-Fi"))
            if joinTitle.count > 0 {
                let cancel = alert.buttons.matching(NSPredicate(format: "label == %@", "Cancel"))
                if cancel.count == 1, cancel.firstMatch.isHittable {
                    cancel.firstMatch.tap()
                    Thread.sleep(forTimeInterval: min(0.5, try budget()))
                }
            }
            if alert.textViews["Join This Apple TV?"].exists {
                let close = alert.buttons.matching(NSPredicate(format: "label == %@", "Close"))
                guard close.count == 1, close.firstMatch.isHittable else {
                    try reject("Observed Apple TV proximity card has no exact Close")
                }
                close.firstMatch.tap()
            }
        }
        let start = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.01))
        let end = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.6))
        start.press(forDuration: 0.1, thenDragTo: end)
        Thread.sleep(forTimeInterval: min(1, try budget()))
        guard springboard.otherElements["cc-root-folder-view"].waitForExistence(timeout: min(5, try budget())) else {
            try reject("Control Center did not open for the routerless precondition")
        }
        let wifi = try controlCenterWiFi(springboard)
        let airplane = try one(springboard.buttons.matching(identifier: "airplane-button"),
                               "visible Airplane Mode tile", timeout: 5)
        let bluetooth = try one(springboard.buttons.matching(identifier: "bluetooth-button"),
                                "visible Bluetooth tile", timeout: 5)
        guard airplane.value as? String == "Off", bluetooth.value as? String == "On" else {
            try reject("Routerless testing requires Airplane Mode off and Bluetooth on")
        }
        let disconnected = ["Not Connected", "Disconnected"]
        guard let initial = wifi.value as? String, initial != "Off" else {
            try reject("Wi-Fi radio is off rather than disconnected")
        }
        if !disconnected.contains(initial) {
            try one(wifi.buttons.matching(identifier: "wifi-button-round"),
                    "Wi-Fi disconnect control", timeout: 5).tap()
        }
        let condition = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            guard (try? self.budget()) != nil else { return false }
            return disconnected.contains(wifi.value as? String ?? "")
        }, object: nil)
        guard XCTWaiter.wait(for: [condition], timeout: min(5, try budget())) == .completed,
              bluetooth.value as? String == "On", airplane.value as? String == "Off" else {
            try reject("iPhone did not reach disconnected Wi-Fi with Bluetooth still on")
        }
        logLine("KIWIX_NETWORK_PRECONDITION wifi=\(wifi.value as? String ?? "") bluetooth=On airplane=Off")
        try capture("network-disconnected")
        let tree = XCTAttachment(string: springboard.debugDescription)
        tree.name = "network-disconnected-hierarchy"
        tree.lifetime = .keepAlways
        add(tree)
        XCUIDevice.shared.press(.home)
    }

    func testNearbyVerify() throws {
        guard environment["KIWIX_NEARBY_OPERATION"] == "verify-received",
              let filename = environment["KIWIX_NEARBY_FILE_NAME"],
              let title = environment["KIWIX_NEARBY_TITLE"],
              let expected = environment["KIWIX_NEARBY_EXPECTED_TEXT"] else {
            try reject("Missing previously received Nearby identity")
        }
        try dismissStaleJoinPrompts(springboard: XCUIApplication(bundleIdentifier: "com.apple.springboard"))
        try prepareNearbyNetwork()
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Receiver did not become foreground for existing-job verification")
        }
        try tap(button("Downloads"))
        let cardQuery = try nearbyDownloadCard(filename)
        let query = cardQuery.buttons.matching(NSPredicate(format: "label == %@", "Open \(title)"))
        for _ in 0..<10 {
            if query.count == 1, usable(query.firstMatch) { break }
            cardQuery.firstMatch.swipeUp()
            _ = try budget()
        }
        let open = try one(query, "Open in the exact previously received archive card", timeout: 10)
        try capture("nearby-existing")
        open.tap()
        try text(expected, in: visibleArchiveWebView(containing: expected))
        try capture("nearby-readable")
    }

    /// Ordinary file intake followed by real foreground sharing. The runner's
    /// private acknowledgement is released only after the paired peer proves reception.
    func testNearbySend() throws {
        guard ["iphone-to-android", "iphone-to-mac", "iphone-to-iphone"].contains(environment["KIWIX_NEARBY_DIRECTION"] ?? ""),
              let filename = environment["KIWIX_NEARBY_STAGED_NAME"],
              let title = environment["KIWIX_NEARBY_TITLE"],
              let expectedText = environment["KIWIX_NEARBY_EXPECTED_TEXT"],
              let nonce = environment["KIWIX_CHECKPOINT_NONCE"],
              let sourceMode = environment["KIWIX_NEARBY_SOURCE_MODE"],
              ["fresh", "existing"].contains(sourceMode),
              environment["KIWIX_NEARBY_BINDING"] != nil else {
            try reject("Missing authorized Nearby sender source")
        }
        productRole = "ours"
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Sender application did not become foreground")
        }
        try dismissStaleJoinPrompts(springboard: XCUIApplication(bundleIdentifier: "com.apple.springboard"))
        if sourceMode == "fresh" {
            try rendezvous("sender-file", checkpoint: false)
            try saveOwnedArchiveCopy(filename, phase: "sender-intake")
        } else {
            try capture("sender-existing")
        }
        let retained = try environment["KIWIX_NEARBY_SOURCE_TAB"].map {
            try selectRetainedTab($0, allowLibraryFallback: true)
        } ?? false
        if !retained {
            try openWorkbenchLibrary()
            try scrollToButton("Open \(title)").tap()
        }
        let article = try visibleArchiveWebView(containing: expectedText)
        let sourceContent = article.descendants(matching: .any).matching(NSPredicate(
            format: "(elementType == %d OR elementType == %d) AND label CONTAINS[c] %@",
            XCUIElement.ElementType.staticText.rawValue, XCUIElement.ElementType.link.rawValue, expectedText))
        guard sourceContent.firstMatch.waitForExistence(timeout: min(30, try budget())) else {
            try reject("Actual sender archive content missing: \(expectedText)")
        }
        try rendezvous("sender-imported", checkpoint: true)
        // Verify the source before leaving the reader: this iOS version can
        // omit an existing iframe's accessibility subtree after SpringBoard.
        // Neither publisher nor connection starts before this precondition.
        try prepareNearbyNetwork()
        app.activate()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Sender did not return from Nearby network setup")
        }
        try tap(button("Nearby"))
        // Bind this run's advertisement to a unique name so a cached older
        // session under the platform default name cannot make the receiver
        // ambiguous. This is the product's ordinary device-name action.
        if let sharing = environment["KIWIX_NEARBY_SHARING_NAME"], !sharing.isEmpty {
            let section = app.buttons.matching(NSPredicate(format: "label == %@", "Device name"))
            if section.count == 1, usable(section.firstMatch) { try tap(section.firstMatch) }
            let field = app.textFields.matching(NSPredicate(format:
                "label CONTAINS %@ OR placeholderValue == %@", "Nearby device name", "Automatic platform name"))
            guard field.count == 1, usable(field.firstMatch) else {
                try reject("Nearby device-name field missing for the run name")
            }
            if field.count == 1, usable(field.firstMatch) {
                let input = field.firstMatch
                input.tap()
                if let current = input.value as? String, !current.isEmpty,
                   current != "Automatic platform name" {
                    input.press(forDuration: 1.0)
                    let selectAll = app.menuItems["Select All"]
                    if selectAll.waitForExistence(timeout: 2) { selectAll.tap() }
                }
                input.typeText(sharing)
                // Submit through the form so editing ends and the keyboard
                // releases; otherwise it covers the Share all control.
                input.typeText("\n")
                let save = app.buttons.matching(NSPredicate(format: "label == %@", "Save device name"))
                if save.count == 1, usable(save.firstMatch) { try tap(save.firstMatch) }
                if app.keyboards.count > 0 { input.typeText("\n") }
                app.swipeDown()
                app.swipeDown()
                _ = try one(app.buttons.matching(NSPredicate(format: "label == %@", "Device name")),
                            "Device name section after saving the run name")
                try capture("sender-named")
            }
        }
        // A previous aborted window can leave this device advertising an old
        // session under the same peer name, which makes the receiver's cards
        // ambiguous. Retract that stale session before publishing again.
        // Unique per-run names already disambiguate cached sessions; retracting
        // an old publication here would churn the identity a paired observer
        // has bound. Retain the stop only for legacy unnamed runs.
        if environment["KIWIX_NEARBY_SHARING_NAME"] == nil {
            let priorStop = app.otherElements.matching(NSPredicate(format: "label == %@ OR label == %@",
                "You’re sharing your library", "You’re sharing your library, region"))
                .buttons.matching(NSPredicate(format: "label == %@", "Stop sharing"))
            if priorStop.count == 1, usable(priorStop.firstMatch) {
                try tap(priorStop.firstMatch)
                let idle = app.otherElements.matching(NSPredicate(format: "label == %@ OR label == %@",
                    "Share your library", "Share your library, region"))
                    .buttons.matching(NSPredicate(format: "label == %@", "Share all"))
                _ = try one(idle, "Idle library-sharing section after stopping a stale session")
                try capture("sender-stale-stopped")
            }
        }
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        var sharingRequested = false
        var joined = false
        var joinVisible = false
        func prompts() throws {
            var sawJoin = false
            for owner in [springboard, app!] {
                for alert in owner.alerts.allElementsBoundByAccessibilityElement {
                    let message = alert.label + " " + alert.staticTexts.allElementsBoundByAccessibilityElement.map(\.label).joined(separator: " ")
                    if message.localizedCaseInsensitiveContains("Unable to join") {
                        try reject("iOS sender could not join Android's reverse network")
                    }
                    let join = alert.buttons["Join"]
                    if join.exists && join.isHittable {
                        if appleLAN { try reject("Apple LAN flow refuses temporary-hotspot Wi-Fi Join") }
                        guard sharingRequested else { try reject("Unrelated Join prompt before sender sharing") }
                        sawJoin = true
                        if !joinVisible {
                            guard !joined else { try reject("Sender requested a second iOS Wi-Fi Join") }
                            joined = true
                            joinVisible = true
                            logLine("KIWIX_NEARBY_JOIN \(nonce) 1")
                            try capture("sender-join")
                            join.tap()
                        }
                    } else if message.localizedCaseInsensitiveContains("Kiwix") {
                        let actions = message.localizedCaseInsensitiveContains("Bluetooth")
                            ? ["OK", "Allow"] : ["Allow", "Allow While Using App", "Allow Once"]
                        for label in actions {
                            let allow = alert.buttons[label]
                            if allow.exists && allow.isHittable { allow.tap(); break }
                        }
                    } else {
                        try reject("Unexpected system alert during Nearby sending: \(message)")
                    }
                }
            }
            if !sawJoin { joinVisible = false }
        }
        try prompts()
        sharingRequested = true
        logLine("KIWIX_NEARBY_JOIN \(nonce) 0")
        let started = ProcessInfo.processInfo.systemUptime
        let share = app.otherElements.matching(NSPredicate(format: "label == %@ OR label == %@",
            "Share your library", "Share your library, region"))
            .buttons.matching(NSPredicate(format: "label == %@", "Share all"))
        try one(share, "Share all in the library-sharing section").tap()
        let stop = app.otherElements.matching(NSPredicate(format: "label == %@ OR label == %@",
            "You’re sharing your library", "You’re sharing your library, region"))
            .buttons.matching(NSPredicate(format: "label == %@", "Stop sharing"))
        var ownsSharing = true
        defer {
            if ownsSharing && stop.count == 1 && usable(stop.firstMatch) { stop.firstMatch.tap() }
        }
        let readyDeadline = Date().addingTimeInterval(min(30, try budget()))
        while Date() < readyDeadline {
            try prompts()
            if stop.count == 1, usable(stop.firstMatch) { break }
            Thread.sleep(forTimeInterval: min(0.5, try budget()))
        }
        guard stop.count == 1, usable(stop.firstMatch) else { try reject("Nearby Share all did not start") }
        try rendezvous("sender-ready", checkpoint: true, whileWaiting: prompts)
        logLine("KIWIX_NEARBY_JOIN \(nonce) \(joined ? 1 : 0)")
        logLine("KIWIX_TIMING nearby_completion_seconds \(ProcessInfo.processInfo.systemUptime - started)")
        stop.firstMatch.tap()
        _ = try one(share, "retired library publisher's Share all control")
        guard stop.count == 0 else { try reject("Library publisher is still active after Stop sharing") }
        ownsSharing = false
        try capture("sender-complete")
        productRole = nil
    }

    /// Cancelling a shared catalog must not leave a duplicate peer or a stuck
    /// action gate while the abandoned browse request is still winding down.
    func testNearbyCancel() throws {
        addUIInterruptionMonitor(withDescription: "Nearby permissions") { alert in
            for label in ["Allow", "OK", "Join", "Allow While Using App"] {
                let button = alert.buttons[label]
                if button.exists && button.isHittable { button.tap(); return true }
            }
            return false
        }
        app.launch()
        guard app.wait(for: .runningForeground, timeout: min(30, try budget())) else {
            try reject("Application did not become foreground")
        }
        try tap(button("Nearby"))
        let find = app.buttons.matching(NSPredicate(format: "label == 'Find nearby'"))
        if find.count > 0 && find.firstMatch.isHittable { find.firstMatch.tap() }
        app.tap()
        let choose = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Choose'"))
        var peer: XCUIElement?
        let findDeadline = Date().addingTimeInterval(40)
        while Date() < findDeadline {
            if choose.count > 0, choose.firstMatch.exists, choose.firstMatch.isHittable, choose.firstMatch.isEnabled {
                peer = choose.firstMatch
                break
            }
            Thread.sleep(forTimeInterval: 0.5)
        }
        guard let peer else { try reject("No hittable nearby device appeared") }
        let before = choose.count
        peer.tap()
        let close = app.buttons.matching(NSPredicate(format: "label == 'Close'")).firstMatch
        guard close.waitForExistence(timeout: 10) else { try reject("Shared catalog did not open") }
        close.tap()
        let deadline = Date().addingTimeInterval(5)
        var stable = false
        while Date() < deadline {
            if choose.count <= before, choose.count > 0, choose.firstMatch.isEnabled {
                stable = true
                break
            }
            Thread.sleep(forTimeInterval: 0.25)
        }
        try capture("nearby-cancel")
        if !stable { try reject("Cancel left a duplicate or disabled peer list") }
    }
}
