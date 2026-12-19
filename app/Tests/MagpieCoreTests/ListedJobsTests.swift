import XCTest
@testable import MagpieCore

final class ListedJobsTests: XCTestCase {
    private func job(_ state: JobState) -> Job {
        Job(input: "https://example.com", inputKind: .link, state: state)
    }

    func testRunningJobsSurviveABurstOfNewerWaitingLinks() {
        // Stored newest first: eight waiting links filed after two running ones.
        let waiting = (0..<8).map { _ in job(.queued) }
        let running = [job(.running), job(.running)]
        let listed = JobsStore.listed(waiting + running, limit: 8)
        XCTAssertEqual(listed.count, 8)
        XCTAssertEqual(listed.prefix(2).map(\.id), running.map(\.id))
        XCTAssertEqual(listed.dropFirst(2).map(\.id), waiting.prefix(6).map(\.id))
    }

    func testOrderIsKeptWhenEverythingFits() {
        let jobs = [job(.queued), job(.running), job(.failed(reason: .unknown))]
        let listed = JobsStore.listed(jobs, limit: 8)
        XCTAssertEqual(listed.map(\.id), [jobs[1].id, jobs[0].id, jobs[2].id])
    }

    func testMoreRunningThanTheLimitAreAllListed() {
        let jobs = (0..<10).map { _ in job(.running) }
        XCTAssertEqual(JobsStore.listed(jobs, limit: 8).count, 10)
    }
}
