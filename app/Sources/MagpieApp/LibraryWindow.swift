import AppKit
import MagpieCore
import SwiftUI

/// The Library window: Browse (filters, notes, one note) and Ask. Thin; the store decides.
struct LibraryWindow: View {
    @ObservedObject var library: LibraryStore
    @ObservedObject var jobs: JobsStore

    private var succeededCount: Int {
        jobs.jobs.filter { if case .succeeded = $0.state { return true } else { return false } }.count
    }

    var body: some View {
        Group {
            switch library.tab {
            case .browse:
                NavigationSplitView {
                    LibrarySidebar(library: library)
                        .navigationSplitViewColumnWidth(min: 180, ideal: 210, max: 280)
                } content: {
                    LibraryNoteList(library: library)
                        .navigationSplitViewColumnWidth(min: 260, ideal: 320, max: 460)
                } detail: {
                    LibraryNoteView(library: library)
                }
            case .ask:
                LibraryAskView(library: library)
            }
        }
        .frame(minWidth: 900, minHeight: 560)
        .toolbar {
            ToolbarItem(placement: .principal) {
                Picker("View", selection: $library.tab) {
                    Text("Browse").tag(LibraryTab.browse)
                    Text("Ask").tag(LibraryTab.ask)
                }
                .pickerStyle(.segmented)
                .frame(width: 180)
            }
        }
        .onAppear {
            library.configure(kbDir: jobs.settings.kbDir)
            library.windowOpened()
        }
        .onDisappear { library.windowClosed() }
        .onChange(of: jobs.settings.kbDir) { _, new in
            library.configure(kbDir: new)
            library.reload()
        }
        .onChange(of: succeededCount) { _, _ in library.reload() }
    }
}
