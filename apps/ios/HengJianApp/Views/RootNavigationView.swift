import HengJianCore
import SwiftUI

enum RootTab: String, CaseIterable, Identifiable {
    case reviews = "检视"
    case upload = "新建"
    case deadlines = "时点"
    case clauses = "条款"
    case settings = "我的"

    var id: String { rawValue }

    var systemImage: String {
        switch self {
        case .reviews: return "doc.text.magnifyingglass"
        case .upload: return "plus.circle.fill"
        case .deadlines: return "calendar.badge.clock"
        case .clauses: return "book.closed"
        case .settings: return "person.crop.circle"
        }
    }
}

struct RootNavigationView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    @State private var selectedTab: RootTab = .reviews
    @State private var sidebarSelection: RootTab? = .reviews
    @State private var activeReviewId: String?

    init() {
        #if DEBUG
        let args = ProcessInfo.processInfo.arguments
        if let idx = args.firstIndex(of: "-demoTab"), idx + 1 < args.count {
            let tabArg = args[idx + 1]
            let resolved: RootTab = switch tabArg {
            case "upload": .upload
            case "deadlines": .deadlines
            case "clauses": .clauses
            case "settings": .settings
            default: .reviews
            }
            _selectedTab = State(initialValue: resolved)
            _sidebarSelection = State(initialValue: resolved)
        }
        if let idx = args.firstIndex(of: "-demoReviewId"), idx + 1 < args.count {
            _activeReviewId = State(initialValue: args[idx + 1])
        }
        #endif
    }

    var body: some View {
        Group {
            if horizontalSizeClass == .regular {
                // Native iPadOS NavigationSplitView sidebar experience
                NavigationSplitView {
                    List(RootTab.allCases, selection: $sidebarSelection) { tab in
                        Label(tab.rawValue, systemImage: tab.systemImage)
                            .tag(tab)
                    }
                    .navigationTitle("衡见")
                } detail: {
                    tabContent(sidebarSelection ?? .reviews)
                }
                .onChange(of: sidebarSelection) { _, newValue in
                    if let newValue {
                        selectedTab = newValue
                    }
                }
            } else {
                // Native iPhone TabView experience
                TabView(selection: $selectedTab) {
                    ForEach(RootTab.allCases) { tab in
                        tabContent(tab)
                            .tabItem {
                                Label(tab.rawValue, systemImage: tab.systemImage)
                            }
                            .tag(tab)
                    }
                }
            }
        }
        .onChange(of: session.incomingPDFURLs.count) { _, newCount in
            if newCount > 0 {
                selectedTab = .upload
                sidebarSelection = .upload
            }
        }
    }

    @ViewBuilder
    private func tabContent(_ tab: RootTab) -> some View {
        switch tab {
        case .reviews:
            CustomersListView(initialReviewId: $activeReviewId)
        case .upload:
            NavigationStack {
                NewReviewView { reviewId in
                    activeReviewId = reviewId
                    selectedTab = .reviews
                    sidebarSelection = .reviews
                }
            }
        case .deadlines:
            NavigationStack {
                DeadlinesListView()
            }
        case .clauses:
            NavigationStack {
                ClausesView()
            }
        case .settings:
            NavigationStack {
                AccountSettingsView()
            }
        }
    }
}
