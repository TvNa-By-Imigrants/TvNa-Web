// Runs the review page's own step logic (tvna/web/static/common.js + tvna/web/static/review.js) with no browser, on clips that have
// several places. Prints one JSON object: {check name: true/false}. Used by tests/test_stage5b_page.py.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

process.on("unhandledRejection", () => {});   // start() cannot load the texts here; that is fine
const dom = () => new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : dom()), apply: () => dom() });
const context = vm.createContext({
  document: dom(), window: dom(), localStorage: { getItem: () => null, setItem() {} },
  location: { hash: "" }, fetch: () => Promise.reject(new Error("offline")), console,
});
const dir = path.join(__dirname, "..", "tvna", "web", "static");
for (const file of ["common.js", "compare.js", "photo-window.js", "review.js"]) vm.runInContext(fs.readFileSync(path.join(dir, file), "utf8"), context, { filename: file });

const run = (code) => vm.runInContext(code, context);
const out = {};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const ID = "tvna_p_68e60fcccb7b42babcf23163af652dc7";
const P = (number, group, extra = {}) => ({ number, place_name: `Place ${number}`, group, place_id: null, photo_count: null, published: false, ...extra });
context.P = P;

// a clip with 3 places: two still to clean, one rejected
context.clipA = { clip_id: "PP-a", places: [P(1, "to_review"), P(2, "problems"), P(3, "rejected")] };
out["clip with places to review and a rejected one: step is clean"] = run("clipStep(clipA)") === "clean";
out["only the places still to clean are listed (1 and 2)"] = same(run("placesAt(clipA, 'clean').map(p => p.number)"), [1, 2]);

// each place has its own step; the clip waits on the earliest
context.clipB = { clip_id: "PP-b", places: [P(1, "ready"), P(2, "ready", { place_id: ID }), P(3, "ready", { place_id: ID, photo_count: 2 }),
                                          P(4, "rejected"), P(5, "ready", { place_id: ID, photo_count: 1, published: true })] };
out["each place's own step: match, photo, publish, done, done"] = same(run("clipB.places.map(placeStep)"), ["match", "photo", "publish", "done", "done"]);
out["the clip waits on its earliest step (match)"] = run("clipStep(clipB)") === "match";
context.clipLate = { clip_id: "PP-l", places: [P(1, "ready", { place_id: ID, photo_count: 1 }), P(2, "ready"), P(3, "to_review")] };
out["a later place with an earlier step sets the clip's step (place 3 to review: clean)"] = run("clipStep(clipLate)") === "clean";
context.clipC = { clip_id: "PP-c", places: [P(1, "ready", { place_id: ID, photo_count: 1 }), P(2, "ready", { place_id: ID, photo_count: 1, published: true })] };
out["places waiting on publish or published: the clip step is publish"] = run("clipStep(clipC)") === "publish";
context.clipHalf = { clip_id: "PP-h", places: [P(1, "ready", { place_id: ID, photo_count: 1, published: true }), P(2, "ready", { place_id: ID, photo_count: 0 })] };
out["one place published, the other has no photo: the clip stays in the list at photo"] =
  same(run("clipHalf.places.map(placeStep)"), ["done", "photo"]) && run("clipStep(clipHalf)") === "photo";
context.clipHalf2 = { clip_id: "PP-h2", places: [P(1, "ready", { place_id: ID, photo_count: 1, published: true }), P(2, "ready")] };
out["one place published, the other not matched: the clip is at match, and only place 2 is to match"] =
  run("clipStep(clipHalf2)") === "match" && same(run("placesAt(clipHalf2, 'match').map(p => p.number)"), [2]);
context.clipD = { clip_id: "PP-d", places: [P(1, "rejected"), P(2, "ready", { place_id: ID, photo_count: 1, published: true })] };
out["every place published or rejected: the clip is done"] = run("clipStep(clipD)") === "done";
out["a done clip opens the edit form only when Show done is on"] =
  run("state.showDone = false; editMode(clipD)") === false
  && run("state.showDone = true; editMode(clipD)") === true
  && run("state.showDone = true; editMode(clipA)") === false;
out["a place with place_id 'new' still waits for match"] = run(`placeStep(P(1, "ready", { place_id: "new" }))`) === "match";
out["a clip stage 4 has not run on (no places list): step is clean"] = run("clipStep({ clip_id: 'PP-e', places: null })") === "clean";

// which place the Clean form opens
run('state.openClip = "PP-a"');
run('state.openPlace = { clipId: "PP-a", number: 2 }');
out["the place you opened stays open (2)"] = run("activeCleanPlace(clipA)") === 2;
run('state.openPlace = { clipId: "PP-a", number: 3 }');
out["an opened place that is not to clean any more (rejected 3): the first still to clean (1)"] = run("activeCleanPlace(clipA)") === 1;
run('state.openPlace = { clipId: "PP-other", number: 2 }');
out["a place of another clip is ignored: the first still to clean"] = run("activeCleanPlace(clipA)") === 1;
context.clipA1 = { clip_id: "PP-a", places: [P(1, "ready"), P(2, "problems"), P(3, "rejected")] };
run('state.openPlace = { clipId: "PP-a", number: 1 }');
out["after place 1 is verified, the next place to clean (2) opens"] = run("activeCleanPlace(clipA1)") === 2;
context.clipA2 = { clip_id: "PP-a", places: [P(1, "ready"), P(2, "ready"), P(3, "rejected")] };
out["after the last place is cleaned there is none to open (null) and the clip moves to match"] =
  run("activeCleanPlace(clipA2)") === null && run("clipStep(clipA2)") === "match";

// moving on to the next clip once this one leaves Clean
context.clips = [context.clipA, { clip_id: "PP-x", places: [P(1, "to_review")] }, { clip_id: "PP-y", places: [P(1, "to_review"), P(2, "to_review")] }];
run('state.clips = clips; state.filter = "clean"; state.showDone = false; state.openClip = "PP-x"');
out["next clean clip after PP-x in the list is PP-y"] = run("nextCleanClip()") === "PP-y";
run('state.openClip = "PP-y"');
out["after the last one it goes back to the first other clip (PP-a)"] = run("nextCleanClip()") === "PP-a";

// ids on the page
out["a real place id is accepted; 'new' and null are not"] =
  run(`realId("${ID}")`) === true && run('realId("new")') === false && run("realId(null)") === false;
context.location.hash = "#PP-fb460817b67c45399928d240e8bf59b7";
out["a real clip id in the address opens that clip"] = run("parseHash()") === "PP-fb460817b67c45399928d240e8bf59b7";
context.location.hash = "#PP-ABC";
out["a bad clip id in the address is ignored"] = run("parseHash()") === null;

// a clip whose places are all rejected: its own step, shown only under "all" and "rejected"
context.rej = { clip_id: "PP-r", places: [P(1, "rejected"), P(2, "rejected")] };
context.mixed = { clip_id: "PP-m", places: [P(1, "rejected"), P(2, "to_review")] };
context.live = { clip_id: "PP-l", places: [P(1, "to_review")] };
out["every place rejected: the clip's step is rejected"] = run("clipStep(rej)") === "rejected";
out["one rejected and one still to clean: the clip is still clean"] = run("clipStep(mixed)") === "clean";
out["no places: not rejected"] = run('clipStep({ clip_id: "PP-e", places: [] })') === "done";
run("state.clips = [rej, live]; state.showDone = false");
const shown = (f) => run(`state.filter = "${f}"; visibleClips().map((c) => c.clip_id)`);
out["filter all shows the rejected clip too"] = same(shown("all"), ["PP-r", "PP-l"]);
out["filter rejected shows only the rejected clip"] = same(shown("rejected"), ["PP-r"]);
out["filter clean does not show the rejected clip"] = same(shown("clean"), ["PP-l"]);
out["counts: rejected 1, clean 1, all 2"] = same(
  run("(({ all, clean, rejected }) => ({ all, clean, rejected }))(stepCounts())"), { all: 2, clean: 1, rejected: 1 });

// the new form fields: an empty list is null (not []), menu lines are trimmed, categories keep their order
out["empty menu -> null; menu lines trimmed"] =
  same(run('listOrNull("")'), null) && same(run('listOrNull(" milk tea \\n\\n cake ")'), ["milk tea", "cake"]);
out["no category ticked -> null; ticked categories kept in order"] =
  same(run("categoryOrNull([])"), null) && same(run('categoryOrNull(["cafe", "bar"])'), ["cafe", "bar"]);
run('state.initial = { place_name: "A", category: null, menu_items: null, price_range: null }; '
  + 'formValues = () => ({ place_name: "A", category: ["cafe"], menu_items: ["milk tea", "cake"], price_range: null })');
out["changedFields sends only the changed new fields (category list, menu lines; empty stays out)"] =
  same(run("changedFields()"), { category: ["cafe"], menu_items: ["milk tea", "cake"] });

// saving a Clean decision with a fake server: the clip stays open for its next place / step, and moves on only when it is rejected or done
const fakeSave = async (groups, saveNumber, kind, others = ["PP-z"]) => {
  const calls = [];
  const server = { clip_id: "PP-s", places: groups.map((g, i) => P(i + 1, g)) };
  const group = { verify: "ready", reject: "rejected" }[kind];
  context.fake = {
    api: async () => { server.places.find((p) => p.number === saveNumber).group = group; return { saved: true, place: { verification_status: kind } }; },
    loadList: async () => { context.fakeClips = [JSON.parse(JSON.stringify(server)), ...others.map((id) => ({ clip_id: id, places: [P(1, "to_review")] }))]; run("state.clips = fakeClips"); },
    openClip: async (id, again) => calls.push(["open", id, again]),
    goClip: (id) => calls.push(["go", id]),
  };
  run(`api = fake.api; loadList = fake.loadList; openClip = fake.openClip; goClip = fake.goClip;
       t = (key) => key; decision = () => ({ changes: {} }); changedFields = () => ({}); showMessage = () => {}; formChanged = () => {};
       state.clips = []; state.filter = "all"; state.showDone = false; state.busy = false; state.flash = null;
       state.form = { version: 1 }; state.openClip = "PP-s"; state.openPlace = { clipId: "PP-s", number: ${saveNumber} }`);
  try { await run('save("x")'); } catch (e) { calls.push(["error", String(e)]); }
  return calls;
};
const stays = (c) => same(c, [["open", "PP-s", true]]);
const moves = (c) => same(c, [["go", "PP-z"]]);
(async () => {
  out["two places: verify place 1 -> stays on the clip (place 2 still to clean)"] = stays(await fakeSave(["to_review", "to_review"], 1, "verify"));
  out["two places: verify place 2 (last) -> stays on the clip, now at match"] = stays(await fakeSave(["ready", "to_review"], 2, "verify"));
  out["two places: verify 1, reject 2 -> stays on the clip (place 1 goes to match)"] = stays(await fakeSave(["ready", "to_review"], 2, "reject"));
  out["two places: reject 1 -> stays on the clip (place 2 still to clean)"] = stays(await fakeSave(["to_review", "to_review"], 1, "reject"));
  out["two places: reject 1 then reject 2 -> every place rejected, moves to the next clip"] = moves(await fakeSave(["rejected", "to_review"], 2, "reject"));
  out["one place: reject -> moves to the next clip"] = moves(await fakeSave(["to_review"], 1, "reject"));
  out["one place: verify -> stays on the clip (match)"] = stays(await fakeSave(["to_review"], 1, "verify"));

  // edit mode publishSaved / saveAndPublish: retry on failure or left-out, reload on 409 save
  const runPublish = async (publishOk, clipPublished) => {
    const msgs = [];
    context.fakePub = {
      api: async () => ({ ok: publishOk, error: publishOk ? null : "boom" }),
      loadList: async () => { context.pubClips = [{ clip_id: "PP-p", places: [P(1, "ready", { place_id: ID, photo_count: 1, published: clipPublished })] }]; run("state.clips = pubClips"); },
      editMessage: (text, kind, retry) => msgs.push([text, kind, retry]),
    };
    run(`api = fakePub.api; loadList = fakePub.loadList; editMessage = fakePub.editMessage;
         state.openClip = "PP-p"; state.flash = null;`);
    const ok = await run("publishSaved()");
    return { ok, msgs, flash: run("state.flash") };
  };
  const pubOk = await runPublish(true, true);
  out["publishSaved: rebuilt and published -> true, flash set"] = pubOk.ok === true && pubOk.flash && pubOk.flash.text === "page.saved_published";
  const pubFail = await runPublish(false, true);
  out["publishSaved: build fails -> false, retry shown, no flash"] = pubFail.ok === false && same(pubFail.msgs, [["page.publish_not_rebuilt", "error", true]]) && pubFail.flash === null;
  const pubLeft = await runPublish(true, false);
  out["publishSaved: clip left out -> false, retry shown, no flash"] = pubLeft.ok === false && same(pubLeft.msgs, [["page.publish_not_rebuilt", "error", true]]) && pubLeft.flash === null;

  const shown409 = [];
  const edit409 = [];
  context.fake409 = {
    api: async () => { const e = new Error("changed"); e.status = 409; throw e; },
    showMessage: (text, kind, reload) => shown409.push([text, kind, reload]),
    editMessage: (text, kind, retry) => edit409.push([text, kind, retry]),
  };
  run(`api = fake409.api; showMessage = fake409.showMessage; editMessage = fake409.editMessage;
       state.busy = false; state.openClip = "PP-p"; state.openPlace = { clipId: "PP-p", number: 1 }; state.clipData = { version: "v1" };`);
  await run("saveAndPublish()");
  out["saveAndPublish: 409 on save shows Reload button, not Retry publish"] =
    same(shown409, [["page.not_saved", "error", true]]) && same(edit409.map((m) => m[0]), ["page.saving"]);

  // reopenPlace (Publish -> Edit -> Clean) clears state.busy before opening Clean so Verify is enabled, and Verify returns to Publish
  let reopenBusy = null;
  context.fakeReopen = {
    api: async () => ({ saved: true, version: "v2" }),
    loadList: async () => {},
    openClip: async () => { reopenBusy = run("state.busy"); },
  };
  run(`api = fakeReopen.api; loadList = fakeReopen.loadList; openClip = fakeReopen.openClip;
       state.busy = false; state.openClip = "PP-p"; state.clipData = { version: "v1" };`);
  await run(`reopenPlace(1, { hidden: false, textContent: "" })`);
  out["reopenPlace: clears state.busy before openClip so Verify is enabled"] = reopenBusy === false;

  const returnCalls = [];
  const serverReopened = { clip_id: "PP-p", places: [P(1, "to_review", { place_id: ID, photo_count: 1 })] };
  context.fakeBack = {
    api: async () => { serverReopened.places[0].group = "ready"; return { saved: true, place: { verification_status: "verified" } }; },
    loadList: async () => { context.backClips = [JSON.parse(JSON.stringify(serverReopened))]; run("state.clips = backClips"); },
    openClip: async (id, again) => returnCalls.push(["open", id, again]),
  };
  run(`api = fakeBack.api; loadList = fakeBack.loadList; openClip = fakeBack.openClip;
       decision = () => ({ changes: { verification_status: "verified" } }); changedFields = () => ({});
       showMessage = () => {}; formChanged = () => {};
       state.busy = false; state.form = { version: "v2" }; state.openClip = "PP-p"; state.openPlace = { clipId: "PP-p", number: 1 };`);
  await run(`save("verify")`);
  out["reopened place verified again -> stays on clip and returns to publish"] =
    same(returnCalls, [["open", "PP-p", true]]) && run(`clipStep(state.clips[0])`) === "publish";

  // looking back: only places that already passed the step, never rejected ones
  context.clipV = { clip_id: "PP-v", places: [P(1, "ready", { place_id: ID }), P(2, "ready"), P(3, "rejected"), P(4, "to_review")] };
  out["look back at clean: places past it (1 and 2), not the rejected one"] = same(run("placesPast(clipV, 'clean').map(p => p.number)"), [1, 2]);
  out["look back at match: only place 1 is past it"] = same(run("placesPast(clipV, 'match').map(p => p.number)"), [1]);

  // the Compare box helpers (tvna/web/static/compare.js)
  context.cmpWork = { place_name: "Tea Kingdom", area: "Chamkar Mon", google_maps_url: null, category: ["cafe"], price_range: [],
                      area_description: [], opening_hours: ["8am-4pm"], menu_items: ["coffee"] };
  context.cmpClip = { place_name: "Tea  kingdom", area: "Toul Kork", google_maps_url: "https://www.google.com/maps/place/x",
                      category: ["Cafe", "bar"], price_range: ["$5"], area_description: [], opening_hours: [], menu_items: ["Coffee", "tea"] };
  out["compare: a clip text that only differs in capitals/spaces is not new; a different one is"] =
    run("compareNewValue(cmpWork, cmpClip, 'place_name')") === null && run("compareNewValue(cmpWork, cmpClip, 'area')") === "Toul Kork";
  out["compare: a null place value takes the clip's value as new; a null/'' clip value is never new"] =
    run("compareNewValue(cmpWork, cmpClip, 'google_maps_url')") !== null
    && run("compareNewValue(cmpWork, { ...cmpClip, area: null }, 'area')") === null
    && run("compareNewValue(cmpWork, { ...cmpClip, area: '' }, 'area')") === null
    && run("compareNewValue(cmpWork, {}, 'area')") === null;
  out["compare: new list items are the ones not there yet, ignoring capitals"] =
    same(run("compareNewItems(cmpWork, cmpClip, 'category')"), ["bar"]) && same(run("compareNewItems(cmpWork, cmpClip, 'menu_items')"), ["tea"]);
  out["compare: add skips '', null, spaces and duplicates (capitals ignored)"] = same(run(
    "(() => { const w = compareCopy(cmpWork); compareAdd(w, 'menu_items', ''); compareAdd(w, 'menu_items', null); " +
    "compareAdd(w, 'menu_items', '  '); compareAdd(w, 'menu_items', ' COFFEE '); compareAdd(w, 'category', ' bar '); return [w.menu_items, w.category]; })()"),
    [["coffee"], ["cafe", "bar"]]);
  out["compare: lines -> list drops blank lines and repeats; list -> lines round-trips"] =
    same(run("compareLines(' a \\n\\n A\\nb  c\\n   ')"), ["a", "b  c"])
    && same(run("compareLines('')"), []) && run("compareText(['x', 'y'])") === "x\ny"
    && same(run("compareLines(compareText(['x', 'y']))"), ["x", "y"]);
  out["compare: body sends '' as null and copies lists; dirty only when something really changed"] =
    same(run("compareBody({ ...compareCopy(cmpWork), place_name: '  ', google_maps_url: '' }).place_name"), null)
    && run("compareDirty({ saved: compareCopy(cmpWork), work: { ...compareCopy(cmpWork), google_maps_url: '' } })") === false
    && run("compareDirty({ saved: compareCopy(cmpWork), work: { ...compareCopy(cmpWork), place_name: 'X' } })") === true
    && run("compareDirty({ saved: compareCopy(cmpWork), work: { ...compareCopy(cmpWork), menu_items: [] } })") === true;
  out["compare: a value that is not text/list comes in as null/[] (filled, null, '', missing)"] = same(run(
    "compareCopy({ place_name: 5, area: null, google_maps_url: '', category: null, menu_items: [1, 'x'] })"),
    { place_name: null, area: null, google_maps_url: "", category: [], price_range: [], area_description: [], opening_hours: [], menu_items: ["x"] });
  context.cmpAnswer = { published: { ...context.cmpWork, popularity: 2, photos: [1, 2], mentions: [1], published_at: "t1" }, clip: context.cmpClip };
  run("compares['tvna_p_a'] = compareStart('tvna_p_a', 1, cmpAnswer)");
  out["compare: start keeps published_at and counts; untouched box is not unsaved; an edit is; cleared again is not"] =
    run("compares['tvna_p_a'].publishedAt") === "t1" && same(run("compares['tvna_p_a'].stats"), { popularity: 2, mentions: 1, photos: 2 })
    && run("compareUnsaved()") === false
    && run("compares['tvna_p_a'].work.menu_items.push('tea'); compareUnsaved()") === true
    && run("compares['tvna_p_a'].work = compareCopy(compares['tvna_p_a'].saved); compareUnsaved()") === false;

  // right after "same place": Continue is blocked while the box has unsaved edits, then it leaves the compare view
  run("renderDetail = () => { rendered = (typeof rendered === 'number' ? rendered : 0) + 1; }");
  run("state.compareAfter = { clipId: 'PP-a', placeId: 'tvna_p_a', number: 1 }; state.openClip = 'PP-a'");
  run("compares['tvna_p_a'].work.menu_items.push('tea')");
  run("compareContinue()");
  out["compare after match: Continue with unsaved edits stays on the compare view"] =
    run("state.compareAfter !== null") === true && run("typeof rendered") === "undefined";
  run("compares['tvna_p_a'].work = compareCopy(compares['tvna_p_a'].saved); compareContinue()");
  out["compare after match: Continue with nothing unsaved leaves the compare view and redraws once"] =
    run("state.compareAfter") === null && run("rendered") === 1;

  // photos in the Compare box
  out["compare photos: only entries with a text url are shown (filled, null, '', missing, not a list)"] =
    same(run("compareUrls([{ url: 'a.jpg' }, { url: '' }, { url: null }, {}, null, 5, { url: 'b.jpg' }])"), ["a.jpg", "b.jpg"])
    && same(run("compareUrls(null)"), []) && same(run("compareUrls(undefined)"), []);
  run("compares.tvna_p_ph = { placeId: 'tvna_p_ph' }; reloaded = 0; opened = 0; compareLoadPhotos = async () => { reloaded += 1; };");
  run("openClip = async () => { opened += 1; }; state.openClip = 'PP-a'; state.editPhotos = null");
  await run("onPhotosChanged('tvna_p_ph')");
  out["compare photos: closing the photo window with a Compare box open reloads only its photos, not the clip"] =
    run("reloaded") === 1 && run("opened") === 0;
  // any other place: the new count shows before the slow list answers, and the clip is not reloaded
  context.photoClip = () => ({ clip_id: "PP-a", places: [P(1, "ready", { place_id: ID, photo_count: 0 })] });
  context.ID = ID;
  const closePhotos = async (count, serverCount) => {
    let answer;
    context.slowList = () => new Promise((done) => { answer = done; });
    run("loadList = async () => { await slowList(); state.clips = [photoClip()]; state.clips[0].places[0].photo_count = serverCount; }");
    context.serverCount = serverCount;
    run("state.clips = [photoClip()]; rendered = 0; opened = 0");
    context.closing = run(`onPhotosChanged(ID, ${count})`);
    const early = { step: run("clipStep(state.clips[0])"), drawn: run("rendered") };
    answer();
    await context.closing;
    return { early, drawn: run("rendered"), opened: run("opened"), step: run("clipStep(state.clips[0])") };
  };
  const added = await closePhotos(1, 1);
  out["photo window closed after adding: Publish step is known and drawn before the list answers"] =
    added.early.step === "publish" && added.early.drawn === 1;
  out["photo window closed: the server agrees, so no second redraw and no clip reload"] =
    added.drawn === 1 && added.opened === 0;
  const stale = await closePhotos(undefined, 1);
  out["photo window closed before the photos loaded (no count): the server's answer redraws the step"] =
    stale.early.step === "photo" && stale.drawn === 2 && stale.step === "publish";

  // the photo window can't be closed while it is working
  run("closed = 0; onPhotosChanged = async () => { closed += 1; }; photoModalState = { placeId: ID, data: { count: 1 }, files: [], busy: true }");
  run("closePhotoModal()");
  out["photo window: Close does nothing while an upload is running"] =
    run("closed") === 0 && run("photoModalState.placeId === ID && photoModalState.busy") === true;
  run("photoModalState.busy = false; closePhotoModal()");
  out["photo window: Close works once the upload is done"] = run("closed") === 1 && run("photoModalState.placeId") === null;
  run("api = async () => { throw new Error('offline'); }; photoModalState = { placeId: ID, data: null, files: [], busy: true }");
  await run("loadPhotoModal(ID)");
  out["photo window: if reloading the photos fails it unlocks, so it can be closed"] = run("photoModalState.busy") === false;

  // Photo step: after adding photos the clip stays there until Next
  run("state.photoWait = 'PP-w'");
  out["photo wait: this clip, now at Publish -> stays in Photo"] = run("photoWaiting('PP-w', 'publish')") === true;
  out["photo wait: another clip, or a step other than Publish -> no hold"] =
    run("photoWaiting('PP-x', 'publish')") === false && run("photoWaiting('PP-w', 'photo')") === false && run("photoWaiting('PP-w', 'match')") === false;
  run("state.photoWait = null");
  out["photo wait: nothing set (null) -> no hold"] = run("photoWaiting('PP-w', 'publish')") === false;

  console.log(JSON.stringify(out));
})();
