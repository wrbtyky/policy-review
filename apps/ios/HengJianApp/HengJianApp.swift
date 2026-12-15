import HengJianCore
import SwiftUI

@main
struct HengJianApp: App {
    @State private var session = AppSession()
    @Environment(\.scenePhase) private var scenePhase
    @State private var isPrivacyShieldVisible = false

    var body: some Scene {
        WindowGroup {
            ZStack {
                Group {
                    if session.isBootstrapping {
                        VStack(spacing: 14) {
                            Image(systemName: "shield.checkered")
                                .font(.system(size: 44, weight: .semibold))
                                .foregroundStyle(HJColors.accent)
                            Text("衡见 · 独立保单检视")
                                .font(.headline)
                                .foregroundStyle(HJColors.inkPrimary)
                            ProgressView()
                                .tint(HJColors.accent)
                        }
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(HJColors.canvas)
                    } else if let recoveryKey = session.pendingRecoveryKey {
                        RecoveryKeyOnboardingView(recoveryKey: recoveryKey) {
                            session.dismissRecoveryKey()
                        }
                    } else if !session.isAuthenticated {
                        AuthView()
                    } else {
                        RootNavigationView()
                    }
                }
                .environment(session)
                .tint(HJColors.accent)

                if session.isAuthenticated && session.isAppLocked {
                    BiometricLockView()
                        .environment(session)
                        .transition(.opacity)
                }

                if isPrivacyShieldVisible && session.isAuthenticated {
                    PrivacyShieldView()
                        .transition(.opacity)
                }
            }
            .task {
                await session.bootstrap()
            }
            .onOpenURL { url in
                session.enqueueIncomingPDF(url)
            }
            .onChange(of: scenePhase) { _, newPhase in
                switch newPhase {
                case .background:
                    isPrivacyShieldVisible = true
                    if session.isAuthenticated && session.biometricLockEnabled {
                        session.isAppLocked = true
                    }
                case .inactive:
                    isPrivacyShieldVisible = true
                case .active:
                    isPrivacyShieldVisible = false
                @unknown default:
                    break
                }
            }
        }
    }
}
