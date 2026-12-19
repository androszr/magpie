import MagpieCore
import SwiftUI

struct DoctorView: View {
    let command: PipelineCommand
    @State private var text = "Checking\u{2026}"
    @State private var running = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ScrollView {
                Text(text)
                    .font(.system(.caption, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack {
                Spacer()
                Button("Run again") { run() }.disabled(running)
            }
        }
        .padding(16)
        .frame(width: 640, height: 360)
        .onAppear { run() }
    }

    private func run() {
        running = true
        text = "Checking\u{2026}"
        let command = command
        Task.detached {
            let report = command.doctorReport()
            await MainActor.run {
                text = report.text.isEmpty ? "Doctor printed nothing." : report.text
                running = false
                Analytics.track("doctor_opened", ["missing_count": .int(report.missingCount)])
            }
        }
    }
}
