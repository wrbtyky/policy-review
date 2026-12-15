// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "HengJianCore",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(
            name: "HengJianCore",
            targets: ["HengJianCore"]
        ),
    ],
    targets: [
        .target(
            name: "HengJianCore",
            swiftSettings: [
                .swiftLanguageMode(.v6),
            ]
        ),
        .testTarget(
            name: "HengJianCoreTests",
            dependencies: ["HengJianCore"],
            swiftSettings: [
                .swiftLanguageMode(.v6),
            ]
        ),
    ]
)
