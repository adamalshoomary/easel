// Runs scrape.js, viewer.js and the bookmark against fake Canvas replies, with jsdom standing in for the tab.
// Checks that a failed, throttled, cut-off or unreadable read is reported as such, never as an empty answer.
//
//   cd easel/tests/browser && npm install && npm test
import {readFileSync} from "node:fs";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import path from "node:path";
import assert from "node:assert/strict";
import {JSDOM} from "jsdom";

const here = path.dirname(fileURLToPath(import.meta.url));
const scripts = path.join(here, "..", "..", "skills", "easel", "scripts");
const ORIGIN = "https://canvas.example.edu";
const SRV = "http://127.0.0.1:1";
let passed = 0;

function reply(status, body, headers = {}) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return {status, ok: status >= 200 && status < 300, headers: {get: (k) => headers[k.toLowerCase()] || null},
    text: async () => text, json: async () => JSON.parse(text), blob: async () => new Blob([text]), clone() { return this; }};
}

// A fake Canvas: routes is {pathWithQuery or path: handler | reply}. Unmatched Canvas paths answer 200 [].
function tab(routes, posted, plan) {
  const dom = new JSDOM("<!doctype html><html><body></body></html>", {url: ORIGIN + "/", runScripts: "outside-only"});
  const w = dom.window;
  const calls = [];
  w.fetch = async (url, opts = {}) => {
    const u = new URL(url, ORIGIN);
    if (url.startsWith(SRV)) {
      const body = opts.body, gone = (plan && plan.breaks) || {};
      if (gone[u.pathname] > 0) { gone[u.pathname]--; throw new TypeError("Failed to fetch"); }
      posted.push({path: u.pathname + u.search, body: typeof body === "string" ? body : null});
      if (u.pathname === "/bundle") return reply(200, plan || {need: [], feedback: []});
      return reply(200, "");
    }
    calls.push(u.pathname + u.search);
    const hit = routes[u.pathname + u.search] || routes[u.pathname];
    if (typeof hit === "function") return hit(calls.filter(c => c === u.pathname + u.search || c === u.pathname).length, opts);
    if (hit) return hit;
    return reply(200, []);
  };
  w.performance = {now: () => Date.now()};
  w.calls = calls;
  return w;
}

async function runScrape(routes, cfg, plan) {
  const posted = [];
  const w = tab(routes, posted, plan);
  const js = readFileSync(path.join(scripts, "scrape.js"), "utf8").replaceAll("__CFG__", () => JSON.stringify({server: SRV, run: "t", version: "test", units: [cfg]}));
  w.eval(js.replace(/\(\d+\s*\*\s*\(i \+ 1\)\)/g, "(1)").replace("const RETRY_MAX_MS = 10000", "const RETRY_MAX_MS = 5"));   // short waits
  await w.__EASEL_RUN;
  const b = posted.find(p => p.path.startsWith("/bundle"));
  return {bundle: b ? JSON.parse(b.body) : null, posted, calls: w.calls};
}

const course = {id: 9, name: "ABC101 Test", course_code: "ABC101"};
const base = {
  "/api/v1/users/self": reply(200, {id: 1, locale: "en-AU"}),
  "/api/v1/courses/9": reply(200, course),
  "/api/v1/courses/9?include[]=syllabus_body&include[]=term&include[]=teachers": reply(200, {...course, syllabus_body: ""}),
  "/api/v1/courses/9/assignments?per_page=100&order_by=due_at&include[]=score_statistics": reply(200, [{id: 101, name: "A1", points_possible: 20, html_url: ORIGIN + "/courses/9/assignments/101"}]),
  "/api/v1/courses/9/students/submissions?student_ids[]=self&include[]=submission_comments&include[]=rubric_assessment&include[]=submission_history&per_page=100":
    reply(200, [{id: 7001, assignment_id: 101, score: 15, workflow_state: "graded", submission_comments: [], attachments: []}]),
};
const unit = {unit: "ABC101", course_id: 9};

async function test(name, fn) { await fn(); passed++; console.log("ok - " + name); }

await test("a good run records 200 for every list and the mark", async () => {
  const {bundle} = await runScrape(base, unit);
  assert.equal(bundle.api_status.submissions, 200);
  assert.equal(bundle.assignments[0].submission.score, 15);
  assert.equal(bundle.api_status.modules, 200);
});

await test("a server error after the retries is reported, not turned into an empty answer", async () => {
  const routes = {...base};
  const key = "/api/v1/courses/9/students/submissions?student_ids[]=self&include[]=submission_comments&include[]=rubric_assessment&include[]=submission_history&per_page=100";
  routes[key] = () => reply(503, "down");
  const {bundle, calls} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.submissions, 503);
  assert.equal(bundle.assignments[0].submission, null);
  assert.equal(calls.filter(c => c === key).length, 5);       // five tries, then give up
});

await test("throttling is retried with the Retry-After wait, then the answer counts", async () => {
  const routes = {...base};
  const key = "/api/v1/courses/9/students/submissions?student_ids[]=self&include[]=submission_comments&include[]=rubric_assessment&include[]=submission_history&per_page=100";
  routes[key] = (n) => n < 3 ? reply(429, "slow down", {"retry-after": "0.001"}) : base[key];
  const {bundle, calls} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.submissions, 200);
  assert.equal(bundle.assignments[0].submission.score, 15);
  assert.equal(calls.filter(c => c === key).length, 3);
});

await test("a cut-off list is incomplete, with the pages that arrived", async () => {
  const routes = {...base};
  routes["/api/v1/courses/9/discussion_topics?only_announcements=true&per_page=100"] = reply(200, [{id: 1, title: "One", message: "<p>x</p>", html_url: ORIGIN + "/x"}],
    {link: `<${ORIGIN}/api/v1/courses/9/discussion_topics?only_announcements=true&per_page=100&page=2>; rel="next"`});
  routes["/api/v1/courses/9/discussion_topics?only_announcements=true&per_page=100&page=2"] = () => reply(502, "bad gateway");
  const {bundle} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.announcements, "incomplete");
  assert.equal(bundle.announcements.length, 0);              // the helper decides what to keep; nothing is passed off as complete
});

await test("an unreadable reply is malformed, not empty", async () => {
  const routes = {...base};
  routes["/api/v1/courses/9/assignment_groups?per_page=100"] = reply(200, "<html>maintenance</html>");
  const {bundle} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.assignment_groups, "malformed");
  assert.deepEqual(bundle.assignment_groups, []);
});

await test("a network failure is status 0, and the run still finishes", async () => {
  const routes = {...base};
  routes["/api/v1/courses/9/users?enrollment_type[]=teacher&enrollment_type[]=ta&enrollment_type[]=designer&include[]=enrollments&per_page=100"] = () => { throw new TypeError("Failed to fetch"); };
  const {bundle, posted} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.staff, 0);
  assert.ok(posted.some(p => p.path.startsWith("/done")));
});

await test("q27: the home page read reports its status, so the helper keeps the last home page when it fails", async () => {
  const home = {url: "homepage", title: "Homepage", front_page: true, body: "<p>Welcome</p>", updated_at: "2026-07-01T00:00:00Z"};
  let routes = {...base, "/api/v1/courses/9/pages?per_page=100": reply(404, {errors: [{message: "not found"}]}), "/api/v1/courses/9/front_page": reply(200, home)};
  let {bundle} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.front_page, 200);
  assert.equal(bundle.api_status.pages, 404);
  assert.deepEqual(bundle.extra_pages.map(p => p.title), ["Homepage"]);
  routes = {...routes, "/api/v1/courses/9/front_page": () => { throw new TypeError("Failed to fetch"); }};
  ({bundle} = await runScrape(routes, unit));
  assert.equal(bundle.api_status.front_page, 0);
  assert.deepEqual(bundle.extra_pages, []);
});

await test("a page that fails inside a module keeps its status for the helper", async () => {
  const routes = {...base};
  routes["/api/v1/courses/9/modules?include[]=items&include[]=content_details&per_page=100"] = reply(200, [{id: 1, name: "Week 1", position: 1,
    items: [{id: 11, type: "Page", title: "Welcome", page_url: "welcome", html_url: ORIGIN + "/courses/9/pages/welcome"}]}]);
  routes["/api/v1/courses/9/pages/welcome"] = () => reply(500, "err");
  const {bundle} = await runScrape(routes, unit);
  const it = bundle.modules[0].items[0];
  assert.equal(it.status, 500);
  assert.equal(it.body_md, undefined);
  assert.equal(bundle.modules[0].items_status, 200);
});

await test("a signed-out tab reports login instead of scraping", async () => {
  const routes = {...base, "/api/v1/users/self": reply(401, {errors: "unauthenticated"})};
  const {bundle, posted} = await runScrape(routes, unit);
  assert.equal(bundle, null);
  assert.ok(posted.some(p => p.path.startsWith("/login")));
});

// ---- viewer.js: annotations and the merged PDF, with failures reported as status text
async function runViewer(fetchImpl, docs = [{key: "7001-601", url: "https://canvadocs.example/view/1"}]) {
  const hash = "#easel=" + encodeURIComponent(JSON.stringify({run: "t", docs}));
  const dom = new JSDOM("<!doctype html><html><body></body></html>", {url: "https://canvadocs.example/view/1" + hash, runScripts: "outside-only"});
  const w = dom.window;
  w.DocViewer = {accessToken: "tok", documentId: "doc1"};
  w.Blob = Blob;                                   // Node's Blob has text(); jsdom's does not
  w.fetch = fetchImpl;
  let saved = null;
  w.URL.createObjectURL = (blob) => { saved = blob; return "blob:x"; };
  w.HTMLAnchorElement.prototype.click = function () {};
  w.FileReader = class { readAsDataURL(blob) { blob.text().then(t => { this.result = "data:x;base64," + Buffer.from(t).toString("base64"); this.onload(); }); } };
  const js = readFileSync(path.join(scripts, "viewer.js"), "utf8").replace(/^\/\/.*$/gm, "");
  const started = w.eval(js);
  for (let i = 0; i < 200 && w.__easelViewer.state !== "saved"; i++) await new Promise(r => setTimeout(r, 10));
  return {started, state: w.__easelViewer, results: JSON.parse(await saved.text()).results};
}

await test("viewer: annotations and the merged PDF are collected", async () => {
  const {results} = await runViewer(async (url, opts = {}) => {
    if (url.endsWith("/annotations")) return reply(200, {data: [{id: "a1", type: "text", page: 0, user_name: "Dr Tutor", contents: "Cite this."}]});
    if (url.endsWith("/merged-documents")) return reply(200, {mergedDocumentId: "m1"});
    if (url.endsWith("/is_ready")) return reply(200, {ready: true});
    if (url.endsWith("/single-use-download-link")) return reply(200, {singleUseDownloadUrl: "https://canvadocs.example/dl"});
    if (url.endsWith("/dl")) return reply(200, "%PDF-1.4 fake");
    return reply(404, "");
  });
  assert.equal(results[0].status, "ok");
  assert.equal(results[0].annotations[0].contents, "Cite this.");
  assert.equal(Buffer.from(results[0].pdf, "base64").toString(), "%PDF-1.4 fake");
});

await test("viewer: a failed annotation read is reported as its status, with nothing invented", async () => {
  const {results} = await runViewer(async (url) => url.endsWith("/annotations") ? reply(503, "down") : reply(404, ""));
  assert.equal(results[0].status, "annotations HTTP 503");
  assert.equal(results[0].pdf, undefined);
});

await test("viewer: a merge that never becomes ready times out with its annotations kept", async () => {
  const {results} = await runViewer(async (url) => {
    if (url.endsWith("/annotations")) return reply(200, {data: [{id: "a1", type: "text", page: 0, contents: "x"}]});
    if (url.endsWith("/merged-documents")) return reply(500, "no");
    return reply(404, "");
  });
  assert.equal(results[0].status, "merge HTTP 500");
  assert.equal(results[0].annotations.length, 1);
});

// ---- Q23: a repeat reads only what changed
const T1 = "2026-10-01T10:00:00+10:00", T2 = "2026-10-19T09:00:00+10:00";
function q23Canvas({pageTime = T1, quizTime = T1, attempts = 1, gqlStatus = 200, nullFile = null, nFiles = 1} = {}) {
  const routes = {...base};
  routes["/api/v1/courses/9/modules?include[]=items&include[]=content_details&per_page=100"] = reply(200, [{id: 1, name: "Week 1", position: 1, items: [
    {id: 11, type: "Page", title: "Welcome", page_url: "welcome", html_url: ORIGIN + "/courses/9/pages/welcome"},
    {id: 12, type: "Quiz", title: "Practice", content_id: 12, html_url: ORIGIN + "/courses/9/modules/items/12"},
    {id: 13, type: "Discussion", title: "Chat", content_id: 13, html_url: ORIGIN + "/courses/9/modules/items/13"}]}]);
  const links = Array.from({length: nFiles}, (_, i) => `<a href="${ORIGIN}/courses/9/files/${600 + i}">f${i}</a>`).join(" ");
  routes["/api/v1/courses/9/pages/welcome"] = reply(200, {title: "Welcome", updated_at: "2026-10-01T00:00:00Z", body: `<p>Hello. ${links}</p>`});
  routes["/api/v1/courses/9/quizzes/12"] = reply(200, {id: 12, description: "<p>Try it.</p>", quiz_type: "practice_quiz"});
  routes["/api/v1/courses/9/quizzes/12/submissions"] = reply(200, {quiz_submissions: Array.from({length: attempts}, (_, i) =>
    ({id: 70 + i, attempt: i + 1, workflow_state: "complete", finished_at: "2026-10-0" + (i + 1) + "T00:00:00Z", score: 5, kept_score: 5}))});
  routes["/api/v1/quiz_submissions/70/questions"] = reply(200, {quiz_submission_questions: []});
  routes["/api/v1/quiz_submissions/71/questions"] = reply(200, {quiz_submission_questions: []});
  routes["/api/v1/courses/9/discussion_topics?per_page=100"] = reply(200, [{id: 13, title: "Chat", message: "<p>Say hi.</p>", last_reply_at: "2026-10-02T00:00:00Z", discussion_subentry_count: 2}]);
  routes["/api/v1/courses/9/discussion_topics/13/view"] = reply(200, {participants: [], view: [{id: 1, user_id: 5, message: "<p>hi</p>", created_at: "2026-10-02T00:00:00Z"}]});
  routes["/api/v1/courses/9/files/" + nullFile] = reply(200, {id: nullFile, display_name: "locked.pdf", size: 3, "content-type": "application/pdf", updated_at: "2026-09-01T00:00:00Z", url: "", locked_for_user: true});
  routes["/api/graphql"] = (n, opts) => {
    const q = JSON.parse(opts.body).query;
    if (q.includes("modulesConnection")) return gqlStatus !== 200 ? reply(gqlStatus, "down") : reply(200, {data: {c9: {modulesConnection: {pageInfo: {hasNextPage: false},
      nodes: [{moduleItems: [{_id: "11", content: {updatedAt: pageTime}}, {_id: "12", content: {updatedAt: quizTime}}, {_id: "13", content: {}}]}]}}}});
    if (q.includes("legacyNode")) {
      const data = {};
      for (const [, k, fid] of q.matchAll(/f(\d+): legacyNode\(type: File, _id: "(\d+)"\)/g))
        data["f" + k] = fid === String(nullFile) ? null : {displayName: `f${fid}.pdf`, contentType: "application/pdf", sizeBytes: 10, updatedAt: "2026-09-01T10:00:00+10:00", url: `${ORIGIN}/files/${fid}/download?verifier=v`};
      return reply(200, {data});
    }
    return reply(200, {data: {course: {gradingStandard: null}}});
  };
  return routes;
}
const lastRun = {prev: {"page:welcome": {s: T1, f: ["600"], m: [["att:7", "Lecture"]], t: []},
                        "quiz:12": {s: T1 + "|70:1:complete:2026-10-01T00:00:00Z:5:5", f: [], m: [], t: []},
                        "disc:13": {s: "2026-10-02T00:00:00Z|2", f: [], m: [], t: []}},
                 media_done: ["att:7"], tools_done: [], last_course: 9};
const unread = (calls, path) => !calls.some(c => c.startsWith(path));

await test("q23: unchanged page, quiz and replies are not read again", async () => {
  const {bundle, calls} = await runScrape(q23Canvas(), {...unit, ...lastRun});
  const [page, quiz, disc] = bundle.modules[0].items;
  assert.ok(unread(calls, "/api/v1/courses/9/pages/welcome") && unread(calls, "/api/v1/courses/9/quizzes/12?") && unread(calls, "/api/v1/courses/9/discussion_topics/13/view"));
  assert.ok(!calls.includes("/api/v1/courses/9/quizzes/12"));
  assert.ok(calls.includes("/api/v1/courses/9/quizzes/12/submissions"));      // the attempt list, every run
  assert.equal(page.reused, true); assert.equal(page.body_md, undefined);
  assert.equal(quiz.reused, true);
  assert.equal(disc.body_md, "Say hi."); assert.deepEqual(disc.replies, {reused: true});
  assert.deepEqual(bundle.check, {mode: "changed", reason: null});
  assert.equal(bundle.stamps["page:welcome"].s, T1);
  assert.deepEqual(bundle.stamps["page:welcome"].b, [ORIGIN + "/courses/9/pages/welcome"]);
  assert.equal(bundle.files["600"].size, 10);                                 // a file in the skipped page is still checked
  assert.deepEqual(bundle.media["att:7"], {reused: true, title: "Lecture"});
  assert.ok(unread(calls, "/api/v1/media_attachments/7"));
});

await test("q23: a moved page time or a missing last value reads the page", async () => {
  let r = await runScrape(q23Canvas({pageTime: T2}), {...unit, ...lastRun});
  assert.ok(r.calls.includes("/api/v1/courses/9/pages/welcome"));
  assert.equal(r.bundle.modules[0].items[0].body_md.startsWith("Hello."), true);
  assert.equal(r.bundle.stamps["page:welcome"].s, T2);
  const prev = {...lastRun.prev}; delete prev["page:welcome"];
  r = await runScrape(q23Canvas(), {...unit, ...lastRun, prev});
  assert.ok(r.calls.includes("/api/v1/courses/9/pages/welcome"));
  assert.equal(r.bundle.check.mode, "changed");
});

await test("q23: a new quiz attempt reads the quiz again", async () => {
  const {bundle, calls} = await runScrape(q23Canvas({attempts: 2}), {...unit, ...lastRun});
  assert.ok(calls.includes("/api/v1/courses/9/quizzes/12"));
  assert.equal(bundle.modules[0].items[1].attempts.attempts.length, 2);
  assert.equal(calls.filter(c => c === "/api/v1/courses/9/quizzes/12/submissions").length, 1);
});

await test("q23: a failed change check is a full read", async () => {
  const {bundle, calls} = await runScrape(q23Canvas({gqlStatus: 500}), {...unit, ...lastRun});
  assert.deepEqual(bundle.check, {mode: "full", reason: "no change times"});
  assert.ok(calls.includes("/api/v1/courses/9/pages/welcome") && calls.includes("/api/v1/courses/9/discussion_topics/13/view"));
  assert.equal(bundle.stamps["page:welcome"], undefined);
});

await test("q23: the daily full read reads everything and still records the times", async () => {
  const {bundle, calls} = await runScrape(q23Canvas(), {...unit, ...lastRun, full: "daily"});
  assert.deepEqual(bundle.check, {mode: "full", reason: "daily"});
  assert.ok(calls.includes("/api/v1/courses/9/pages/welcome") && calls.includes("/api/v1/courses/9/quizzes/12"));
  assert.equal(bundle.stamps["page:welcome"].s, T1);
  assert.equal(bundle.stamps["quiz:12"].s, lastRun.prev["quiz:12"].s);
  assert.equal(bundle.stamps["disc:13"].s, lastRun.prev["disc:13"].s);
});

await test("q23: file details come 20 at a time from GraphQL, and through REST when GraphQL gives no download link", async () => {
  const {bundle, calls} = await runScrape(q23Canvas({nFiles: 25, nullFile: 603}), {...unit, full: "first"});
  assert.equal(calls.filter(c => c === "/api/graphql").length, 1 + 1 + 2);   // change times, grade scale, two batches
  assert.ok(calls.includes("/api/v1/courses/9/files/603"));
  assert.equal(calls.filter(c => /\/files\/\d+$/.test(c)).length, 1);
  assert.deepEqual(bundle.files["600"], {id: "600", display_name: "f600.pdf", size: 10, content_type: "application/pdf", updated_at: "2026-09-01T00:00:00Z", locked: false});
  assert.equal(bundle.files["603"].locked, true);
});

await test("q23: a discussion closed to new replies is reused, and discussions outside modules keep Canvas's order", async () => {
  const routes = q23Canvas();
  routes["/api/v1/courses/9/discussion_topics?per_page=100"] = reply(200, [
    {id: 13, title: "Chat", message: "<p>Say hi.</p>", last_reply_at: "2026-10-02T00:00:00Z", discussion_subentry_count: 2, locked_for_user: true},
    {id: 21, title: "Changed", message: "<p>a</p>", last_reply_at: "2026-10-19T00:00:00Z", discussion_subentry_count: 5},
    {id: 22, title: "Same", message: "<p>b</p>", last_reply_at: "2026-10-01T00:00:00Z", discussion_subentry_count: 1}]);
  routes["/api/v1/courses/9/discussion_topics/21/view"] = reply(200, {participants: [], view: []});
  const prev = {...lastRun.prev, "disc:21": {s: "2026-10-18T00:00:00Z|4", f: [], m: [], t: []}, "disc:22": {s: "2026-10-01T00:00:00Z|1", f: [], m: [], t: []}};
  const {bundle, calls} = await runScrape(routes, {...unit, ...lastRun, prev});
  assert.deepEqual(bundle.modules[0].items[2].replies, {reused: true});
  assert.deepEqual(bundle.extra_discussions.map(d => d.id), [21, 22]);       // the read one first, as Canvas lists them
  assert.deepEqual(bundle.extra_discussions[1].replies, {reused: true});
  assert.ok(calls.includes("/api/v1/courses/9/discussion_topics/21/view") && !calls.includes("/api/v1/courses/9/discussion_topics/22/view"));
});

await test("q23: a host that refused a download without cookies gets cookies first after that", async () => {
  const routes = q23Canvas({nFiles: 6});
  const tries = [];
  for (let i = 0; i < 6; i++) routes[`/files/${600 + i}/download`] = (n, opts) => {
    tries.push(opts.credentials);
    if (opts.credentials === "omit") throw new TypeError("Failed to fetch");
    return reply(200, "x");
  };
  await runScrape(routes, {...unit, full: "first"}, {need: ["600", "601", "602", "603", "604", "605"], feedback: []});
  // three downloads run at once, so the first three try without cookies; the other three go straight to cookies
  assert.equal(tries.filter(t => t === "omit").length, 3);
  assert.equal(tries.filter(t => t === "include").length, 6);
});

await test("a short break in the network costs no file and no message to easel", async () => {
  const routes = q23Canvas({nFiles: 3});
  const broken = {600: 2, 601: 99};          // 600: both tries of one moment. 601: the network never comes back for it.
  for (let i = 0; i < 3; i++) routes[`/files/${600 + i}/download`] = () => {
    if (broken[600 + i]-- > 0) throw new TypeError("Failed to fetch");
    return i === 2 ? reply(403, "no") : reply(200, "x");
  };
  const {posted, calls, bundle} = await runScrape(routes, {...unit, full: "first"}, {need: ["600", "601", "602"], feedback: [], breaks: {"/bundle": 1, "/file": 2, "/done": 1}});
  assert.ok(bundle);
  assert.deepEqual(posted.filter(p => p.path.startsWith("/file?")).map(p => new URLSearchParams(p.path.split("?")[1]).get("id")), ["600"]);
  assert.deepEqual(posted.filter(p => p.path.startsWith("/file_failed")).map(p => new URLSearchParams(p.path.split("?")[1])).map(q => [q.get("id"), q.get("status")]).sort(), [["601", "0"], ["602", "403"]]);
  assert.equal(calls.filter(c => c.startsWith("/files/601/")).length, 6);       // three rounds, with and without cookies
  assert.equal(calls.filter(c => c.startsWith("/files/602/")).length, 2);       // Canvas said no, and easel does not ask again
  assert.equal(JSON.parse(posted.find(p => p.path.startsWith("/done")).body).got, 1);
});

await test("the first contact with easel gets more tries", async () => {
  const py = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const loader = execFileSync(py, ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import easel; easel.set_origin(sys.argv[2]); sys.stdout.write(easel.loader_js(8765, 'r1'))", scripts, ORIGIN], {encoding: "utf8"});
  const w = new JSDOM("<!doctype html>", {url: ORIGIN + "/", runScripts: "outside-only"}).window, asked = [];
  w.fetch = async (url) => { asked.push(url); if (asked.length < 3) throw new TypeError("Failed to fetch"); return reply(200, "'easel started'"); };
  assert.equal(await w.eval(loader.replace(/^await /, "").replaceAll("1000", "1")), "PERMISSION_UNKNOWN");
  assert.equal(await w.__easel, "easel started");
  assert.deepEqual(asked, ["", "&again=1", "&again=2"].map(x => "http://127.0.0.1:8765/scrape.js?run=r1" + x));
  w.close();
});

await test("q24: a locked file keeps Canvas's reason and unlock time, and is never fetched without a link", async () => {
  const routes = q23Canvas({nFiles: 2, nullFile: 601});
  routes["/api/v1/courses/9/files/601"] = reply(200, {id: 601, display_name: "exam.pdf", size: 3, "content-type": "application/pdf", updated_at: "2026-10-18T08:21:32Z",
    url: "", locked_for_user: true, lock_explanation: "This file is locked until 23 Oct at 17:00.", unlock_at: null,
    lock_info: {unlock_at: "2026-10-23T07:00:00Z", context_module: {id: 4, name: "Practice Exam"}}});
  const {bundle, posted, calls} = await runScrape(routes, {...unit, full: "first"}, {need: ["601"], feedback: []});
  assert.equal(bundle.files["601"].locked, true);
  assert.equal(bundle.files["601"].lock_explanation, "This file is locked until 23 Oct at 17:00.");
  assert.equal(bundle.files["601"].unlock_at, "2026-10-23T07:00:00Z");
  assert.equal(bundle.files["600"].unlock_at, undefined);
  assert.ok(posted.some(p => p.path.startsWith("/file_failed?unit=ABC101&id=601&status=no%20link")));
  assert.ok(!calls.includes("/"));                             // an empty link would fetch Canvas's Dashboard
});

await test("q24: a failed course read records no syllabus, so the helper keeps the last one with its links", async () => {
  const routes = {...base};
  routes["/api/v1/courses/9?include[]=syllabus_body&include[]=term&include[]=teachers"] = () => reply(503, "down");
  const {bundle} = await runScrape(routes, unit);
  assert.equal(bundle.api_status.course, 503);
  assert.equal(bundle.syllabus_md, "");
  assert.equal(bundle.coverage.by[ORIGIN + "/courses/9/assignments/syllabus"], undefined);
  const ok = await runScrape(base, unit);
  assert.deepEqual(ok.bundle.coverage.by[ORIGIN + "/courses/9/assignments/syllabus"], [0, 0]);
});

// ---- Q29: the bookmark. The helper builds it; PYTHON names the Python that runs the helper.
function bookmarkCode() {
  const py = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const prog = "import sys; sys.path.insert(0, sys.argv[1]); import easel; easel.set_origin(sys.argv[2]); sys.stdout.write(easel.bookmark_code()[0])";
  return execFileSync(py, ["-c", prog, scripts, ORIGIN], {encoding: "utf8"});
}
const BOOKMARK = bookmarkCode();
const note = (w) => (w.document.getElementById("easel-note") || {}).textContent || "";
async function until(w, test, ms = 5000) {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 20))) if (test(note(w))) return note(w);
  return note(w);
}

// A Canvas page with easel runs waiting on the given ports: {port: answer to /bookmark}. Returns the page and what it asked.
function canvasPage(runs, scrape = "window.__EASEL_RUN = Promise.resolve('done'); 'easel started'") {
  const dom = new JSDOM("<!doctype html><html><body></body></html>", {url: ORIGIN + "/courses/9", runScripts: "outside-only"});
  const w = dom.window, asked = [];
  w.fetch = async (url) => {
    const u = new URL(url);
    asked.push(u.port + u.pathname + u.search);
    const run = runs[u.port];
    if (!run) throw new TypeError("Failed to fetch");
    if (u.pathname === "/bookmark") return reply(200, run);
    if (u.pathname === "/scrape.js") return reply(200, scrape);
    return reply(200, "");
  };
  return {w, asked};
}

await test("bookmark: two waiting runs get no click, and the page names both", async () => {
  const {w, asked} = canvasPage({8765: {easel: "bookmark", run: "r1", units: ["ABC101"], waiting: true},
                                 8770: {easel: "bookmark", run: "r2", units: ["XYZ202", "ABC101"], waiting: true}});
  w.eval(BOOKMARK);
  const said = await until(w, t => !t.startsWith("easel: looking"));
  assert.equal(said, "easel: 2 easel runs wait for this click (ABC101; XYZ202 ABC101). Nothing was read. Stop all but one with Ctrl-C, then click the bookmark again.");
  assert.equal(asked.filter(a => a.includes("/scrape.js")).length, 0);
  assert.equal(asked.filter(a => a.endsWith("/bookmark")).length, 20);       // every port that a run can take
  w.close();         // ends the page's timers, such as the bookmark's limit on each port
});

await test("bookmark: the one waiting run gets the click, and Chrome asks before the tab leaves while Canvas is read", async () => {
  const slow = "window.__EASEL_RUN = new Promise(r => setTimeout(() => r('done'), 300)); 'easel started'";
  const {w, asked} = canvasPage({8766: {easel: "bookmark", run: "r 1", units: ["ABC101"], waiting: true},
                                 8767: {easel: "bookmark", run: "r2", units: ["XYZ202"], waiting: false}}, slow);
  w.eval(BOOKMARK);
  assert.match(await until(w, t => t.startsWith("easel: reading")), /^easel: reading ABC101 from Canvas/);
  const id = BOOKMARK.match(/V = "([0-9a-f]{10})"/)[1];
  assert.ok(asked.includes(`8766/scrape.js?run=r%201&bookmark=${id}`), asked.join(" "));
  const leave = () => { const e = new w.Event("beforeunload", {cancelable: true}); w.dispatchEvent(e); return e.defaultPrevented; };
  assert.equal(leave(), true);
  assert.equal(await until(w, t => t.startsWith("easel: finished")), "easel: finished reading Canvas. The terminal shows the rest.");
  assert.equal(leave(), false);
  w.close();
});

await test("bookmark: a page of another site reads nothing", async () => {
  const dom = new JSDOM("<!doctype html><html><body></body></html>", {url: "https://elsewhere.example/", runScripts: "outside-only"});
  let asked = 0;
  dom.window.fetch = async () => { asked++; throw new TypeError("no"); };
  dom.window.eval(BOOKMARK);
  assert.equal(await until(dom.window, t => t !== ""), `easel: open ${ORIGIN} in this tab, then click the bookmark again. Nothing was read.`);
  assert.equal(asked, 0);
  dom.window.close();
});

await test("bookmark: on the document viewer, the second click collects the feedback and says when it is done", async () => {
  const hash = "#easel=" + encodeURIComponent(JSON.stringify({run: "t", docs: [{key: "7001-601", url: "https://canvadocs.example/view/1"}]}));
  const dom = new JSDOM("<!doctype html><html><body></body></html>", {url: "https://canvadocs.example/view/1" + hash, runScripts: "outside-only"});
  const w = dom.window;
  w.DocViewer = {accessToken: "tok", documentId: "doc1"};
  w.Blob = Blob;
  let saved = null;
  w.URL.createObjectURL = (blob) => { saved = blob; return "blob:x"; };
  w.HTMLAnchorElement.prototype.click = function () {};
  w.fetch = async (url) => url.endsWith("/annotations") ? reply(200, {data: []}) : reply(404, "");
  w.eval(BOOKMARK);
  const said = await until(w, t => t.startsWith("easel: finished"), 4000);
  assert.equal(said, "easel: finished. Chrome saved one file for easel, and easel deletes it. You can close this tab.");
  assert.equal(JSON.parse(await saved.text()).results[0].status, "no annotations");
  w.close();
});

await test("bookmark: a document viewer page that no easel run opened reads nothing", async () => {
  const dom = new JSDOM("<!doctype html><html><body></body></html>", {url: "https://canvadocs.example/view/1", runScripts: "outside-only"});
  let asked = 0;
  dom.window.fetch = async () => { asked++; return reply(404, ""); };
  dom.window.eval(BOOKMARK);
  assert.equal(await until(dom.window, t => t !== ""), "easel: this page did not come from an easel run. Nothing was read.");
  assert.equal(asked, 0);
  dom.window.close();
});

console.log(`${passed} browser-script tests passed`);
