import AppKit
import MagpieCore
import SwiftUI

/// The Library window: Browse (filters, notes, one note) and Ask. Thin; the store decides.
struct LibraryWindow: View {
    @ObservedObject var library: LibraryStore
    @ObservedObject var jobs: JobsStore
    @State private var baseError: String?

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
        .background(Signal.canvas)
        .background(DarkWindowAppearance())
        .environment(\.colorScheme, .dark)
        .tint(Signal.accent)
        .toolbarBackground(Signal.surface, for: .windowToolbar)
        .toolbarBackground(.visible, for: .windowToolbar)
        .background(
            Button("Find") { library.requestSearchFocus() }
                .keyboardShortcut("f", modifiers: .command)
                .frame(width: 0, height: 0)
                .opacity(0)
                .accessibilityHidden(true)
        )
        .toolbar {
            ToolbarItem(placement: .principal) {
                HStack(spacing: 12) {
                    Picker("Knowledge base", selection: Binding(
                        get: { jobs.bases.current },
                        set: {
                            BaseActions.use($0, surface: "library", store: jobs, command: AppContext.command) { baseError = $0 }
                        }
                    )) {
                        ForEach(jobs.bases.bases) { base in Text(base.name).tag(base.id) }
                    }
                    .labelsHidden()
                    .frame(width: 180)
                    .help("The knowledge base this window browses and asks")
                    Picker("View", selection: $library.tab) {
                        Text("Browse").tag(LibraryTab.browse)
                        Text("Ask").tag(LibraryTab.ask)
                    }
                    .pickerStyle(.segmented)
                    .frame(width: 180)
                }
            }
        }
        .onAppear {
            library.configure(base: jobs.bases.currentBase)
            library.windowOpened()
            BaseActions.reload(jobs, AppContext.command)
        }
        .onDisappear { library.windowClosed() }
        .alert("Could not switch the knowledge base", isPresented: Binding(
            get: { baseError != nil }, set: { if !$0 { baseError = nil } }
        )) {
            Button("OK", role: .cancel) { baseError = nil }
        } message: {
            Text(baseError ?? "")
        }
        .onChange(of: jobs.bases.currentBase) { _, new in
            library.configure(base: new)
            library.reload()
        }
        .onChange(of: succeededCount) { _, _ in library.reload() }
    }
}
