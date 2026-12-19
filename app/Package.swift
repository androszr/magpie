// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "Magpie",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Magpie", targets: ["MagpieApp"]),
        .library(name: "MagpieCore", targets: ["MagpieCore"]),
    ],
    targets: [
        .target(name: "MagpieCore"),
        .executableTarget(name: "MagpieApp", dependencies: ["MagpieCore"]),
        .testTarget(
            name: "MagpieCoreTests",
            dependencies: ["MagpieCore"],
            resources: [.copy("Fixtures")]
        ),
    ],
    swiftLanguageVersions: [.v5]
)
