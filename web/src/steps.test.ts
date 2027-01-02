import { describe, expect, it } from "vitest";
import type { Source, StepValues } from "./api";
import {
  addStep, allReady, applyChanges, connect, converted, disconnect, canFollow, changesFrom, earlier, FIRST_STEP, gone, handlersAfter, isFirst, lostSources,
  ITEM, output, pass, rebase, result, removeStep, renameStep, setNext, updateStep, type EditedStep, whyNot,
} from "./steps";

const RUN = { name: "message", value: "", step: "__initial__", artifact: null };
const step = (id: string, next: string[] = [], from: string | null = null, more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs: from ? [output(from)] : [RUN], repeats: null, next, when: "turn",
  stops_run: false, others: {}, ...more,
});
/** draft leads to facts and style, which both lead to join. */
const BRANCH = [
  step("draft", ["facts", "style"]), step("facts", ["join"], "draft"), step("style", ["join"], "draft"),
  step("join", [], null, { handler: "split", agent: null, inputs: [output("facts", "facts"), output("style", "style")] }),
];
const LINE = [step("draft", ["check"]), step("check", [], "draft")];
const open = (base: StepValues[]) => applyChanges(base, null);
const ids = (steps: EditedStep[]) => steps.map(({ id }) => id);
const find = (steps: EditedStep[], id: string) => steps.find((each) => each.id === id)!;

/** What is sent must lead back to what is shown. */
function there(base: StepValues[], edited: EditedStep[]) {
  const sent = JSON.parse(JSON.stringify(changesFrom(base, edited)));
  expect(applyChanges(base, sent)).toEqual(edited);
  return sent;
}

describe("what is sent", () => {
  it("is nothing when nothing changed, or was changed back", () => {
    expect(changesFrom(BRANCH, open(BRANCH))).toBeNull();
    const there = updateStep(open(LINE), "check", { when: "ready" });
    expect(changesFrom(LINE, updateStep(there, "check", { when: "turn" }))).toBeNull();
    expect(changesFrom(LINE, renameStep(renameStep(open(LINE), "draft", "x"), "x", "draft"))).toBeNull();
    expect(changesFrom(LINE, setNext(setNext(open(LINE), "draft", []), "draft", ["check"]))).toBeNull();
  });

  it("has only the fields that changed", () => {
    expect(there(LINE, updateStep(open(LINE), "check", { when: "ready" }))).toEqual({ changed: { check: { when: "ready" } } });
    expect(there(LINE, renameStep(open(LINE), "draft", "write"))).toEqual({
      changed: { draft: { id: "write" }, check: { inputs: [{ ...output("write") }] } },
    });
  });

  it("leads back to the same steps after many changes", () => {
    let steps = open(BRANCH);
    for (const change of [
      (now: EditedStep[]) => addStep(now, { after: "draft" }).steps,
      (now: EditedStep[]) => addStep(now, { after: "draft", branch: true }).steps,
      (now: EditedStep[]) => renameStep(now, "step-1", "facts-2"),
      (now: EditedStep[]) => removeStep(now, "style"),
      (now: EditedStep[]) => addStep(now, { after: null }).steps,
      (now: EditedStep[]) => renameStep(now, "draft", "style"),
      (now: EditedStep[]) => addStep(now, { after: "join" }).steps,
      (now: EditedStep[]) => removeStep(now, "facts-2"),
      (now: EditedStep[]) => setNext(now, "style", ["join"]),
    ]) {
      steps = change(steps);
      there(BRANCH, steps);
    }
    expect(new Set(ids(steps)).size).toBe(steps.length);
  });

  it("can be put onto a newer file", () => {
    const sent = changesFrom(LINE, addStep(updateStep(open(LINE), "check", { when: "ready" }), { after: "check" }).steps);
    const newer = [step("draft", ["theirs"], null, { agent: "better" }), step("theirs", ["check"], "draft"), step("check", [], "theirs")];
    const both = applyChanges(newer, sent);
    expect(ids(both)).toEqual(["draft", "theirs", "check", "step-1"]);
    expect(find(both, "draft").agent).toBe("better");
    expect(find(both, "check").when).toBe("ready");
    expect(gone(newer, sent)).toEqual([]);
    expect(gone([newer[0]!], sent)).toEqual(["check"]);
  });
});

describe("moving changes to a file that someone else changed", () => {
  /** Make the same kind of moves as the page, then move them to the newer file. */
  const move = (edited: EditedStep[], newer: StepValues[], base = LINE) => {
    const { changes, notes } = rebase(base, changesFrom(base, edited), newer);
    return { steps: applyChanges(newer, changes), notes, changes };
  };
  const nexts = (steps: EditedStep[]) => Object.fromEntries(steps.map(({ id, next }) => [id, next]));

  it("gives my step another name if theirs has it, and leaves theirs alone", () => {
    const theirs = step("step-1", [], "check", { agent: "theirs" });
    const newer = [LINE[0]!, step("check", ["step-1"], "draft"), theirs];
    let mine = addStep(open(LINE), { after: "check" });
    mine = addStep(mine.steps, { after: mine.added }); // Uses the output of the first
    const { steps, notes } = move(mine.steps, newer);
    expect(ids(steps)).toEqual(["draft", "check", "step-3", "step-2", "step-1"]);
    expect(find(steps, "step-1")).toMatchObject(theirs);
    expect(find(steps, "step-2").inputs).toEqual([output("step-3")]);
    expect(find(steps, "check").next.sort()).toEqual(["step-1", "step-3"]);
    expect(notes).toEqual(["Someone else added a step called step-1, so yours is now called step-3."]);
    expect(nexts(removeStep(steps, "step-3"))["check"]).toContain("step-1");
  });

  it("does the same for a step that I renamed", () => {
    const newer = [step("draft", ["check", "final"]), LINE[1]!, step("final", [], "draft")];
    const { steps } = move(renameStep(open(LINE), "check", "final"), newer);
    expect(steps.map(({ was, id }) => [was, id])).toEqual([["draft", "draft"], ["check", "final-2"], ["final", "final"]]);
    expect(find(steps, "draft").next).toEqual(["final-2", "final"]);
  });

  it("keeps a step that they connected where I inserted one", () => {
    const newer = [step("draft", ["check", "legal"]), LINE[1]!, step("legal", [], "draft")];
    const { steps } = move(addStep(open(LINE), { after: "draft" }).steps, newer);
    expect(nexts(steps)).toEqual({ draft: ["step-1", "legal"], "step-1": ["check"], check: [], legal: [] });
  });

  it("keeps steps that they put after, or before, one that I deleted", () => {
    const after = [LINE[0]!, step("check", ["audit"], "draft"), step("audit", [], null, { inputs: [] })];
    expect(nexts(move(removeStep(open(LINE), "check"), after).steps)).toEqual({ draft: ["audit"], audit: [] });
    const before = [step("draft", ["theirs"]), step("theirs", ["check"], "draft"), step("check", [], "theirs")];
    expect(nexts(move(removeStep(open(LINE), "check"), before).steps)).toEqual({ draft: ["theirs"], theirs: [] });
  });

  it("follows my new names in what they added", () => {
    const newer = [step("draft", ["check", "legal"]), LINE[1]!, step("legal", [], "draft")];
    const { steps } = move(renameStep(open(LINE), "draft", "outline"), newer);
    expect(find(steps, "legal").inputs).toEqual([output("outline")]);
    expect(steps.flatMap(({ id }) => lostSources(steps, id))).toEqual([]);
  });

  it("keeps their change to what I only changed by renaming another step", () => {
    const theirs = [output("draft", "text"), { name: "rules", value: "Be kind", step: null, artifact: null }];
    const { steps, notes } = move(renameStep(open(LINE), "draft", "x"), [LINE[0]!, step("check", [], null, { inputs: theirs })]);
    expect(find(steps, "check").inputs.map(({ value }) => value)).toEqual(["x.text", "Be kind"]);
    expect(notes).toEqual([]);
  });

  it("says so when both changed the same thing, or I deleted what they changed", () => {
    const newer = [LINE[0]!, step("check", [], "draft", { agent: null, handler: "split" })];
    const { steps, notes } = move(updateStep(open(LINE), "check", { agent: "mine" }), newer);
    expect(find(steps, "check")).toMatchObject({ agent: "mine", handler: null });
    expect(notes).toEqual(["You both changed what check does. Your change is used."]);
    expect(move(removeStep(open(LINE), "check"), newer).notes).toEqual(["You deleted check, which someone else has changed."]);
  });

  it("still says what they removed, and doesn't lead to it", () => {
    const mine = addStep(updateStep(open(LINE), "check", { when: "ready" }), { after: "draft" }).steps;
    const { steps, changes } = move(mine, [step("draft")]);
    expect(gone([step("draft")], changes)).toEqual(["check"]);
    expect(nexts(steps)).toEqual({ draft: ["step-1"], "step-1": [] });
  });

  it("changes nothing if the file is the same", () => {
    const sent = changesFrom(BRANCH, renameStep(addStep(removeStep(open(BRANCH), "facts"), { after: "draft" }).steps, "join", "end"));
    expect(rebase(BRANCH, sent, BRANCH)).toEqual({ changes: sent, notes: [] });
    expect(rebase(BRANCH, null, LINE)).toEqual({ changes: null, notes: [] });
  });
});

describe("when steps run", () => {
  it("changes them all at once", () => {
    const steps = allReady(open(BRANCH), ["facts", "style"]);
    expect(there(BRANCH, steps)).toEqual({ changed: { facts: { when: "ready" }, style: { when: "ready" } } });
  });
  it("is as soon as it's ready for new steps", () => {
    expect(find(addStep(open(LINE), { after: "check" }).steps, "step-1").when).toBe("ready");
    expect(FIRST_STEP.added![0]!.when).toBe("ready");
  });
  it("understands steps kept by 0.18.0, in the same order as they arrive now", () => {
    const older = (parallel: boolean, others = {}) => {
      const { when: _, stops_run, others: __, ...rest } = LINE[0]!;
      return { ...rest, parallel, stops_run, others };
    };
    const now = (when: StepValues["when"]) => JSON.stringify({ ...LINE[0]!, when });
    expect(JSON.stringify(converted(older(true)))).toBe(now("group"));
    expect(JSON.stringify(converted(older(false)))).toBe(now("turn"));
    expect(JSON.stringify(converted(older(false, { mode: "async" })))).toBe(now("ready"));
    expect(converted({ agent: "x" })).toEqual({ agent: "x" });
  });
  it("says if both changed it", () => {
    const newer = [LINE[0]!, { ...LINE[1]!, when: "group" as const }];
    expect(rebase(LINE, { changed: { check: { when: "ready" } } }, newer).notes).toEqual(["You both changed when check runs. Your change is used."]);
  });
});

describe("adding", () => {
  it("connects a step to the one before, and uses its output", () => {
    const { steps, added } = addStep(open(LINE), { after: "check" });
    expect(added).toBe("step-1");
    expect(find(steps, "check").next).toEqual(["step-1"]);
    expect(find(steps, "step-1")).toMatchObject({ inputs: [output("check")], next: [], stops_run: true, was: null });
    expect(addStep(steps, { after: "check" }).added).toBe("step-2");
  });

  it("goes between two steps, and the later one receives its output", () => {
    const { steps } = addStep(open(LINE), { after: "draft" });
    expect(ids(steps)).toEqual(["draft", "step-1", "check"]);
    expect(steps.map(({ next }) => next)).toEqual([["step-1"], ["check"], []]);
    expect(find(steps, "check").inputs).toEqual([output("step-1")]);
    expect(lostSources(steps, "check")).toEqual([]);
  });

  it("can start a branch", () => {
    const { steps } = addStep(open(LINE), { after: "draft", branch: true });
    expect(find(steps, "draft").next).toEqual(["check", "step-1"]);
    expect(find(steps, "step-1").next).toEqual([]);
  });

  it("before the first step, takes the run's message from it", () => {
    const { steps } = addStep(open(LINE), { after: null });
    expect(ids(steps)).toEqual(["step-1", "draft", "check"]);
    expect(steps[0]).toMatchObject({ inputs: [RUN], next: ["draft"] });
    expect(find(steps, "draft").inputs).toEqual([output("step-1")]);
    there(LINE, steps);
    expect(changesFrom(LINE, removeStep(steps, "step-1"))).toBeNull();
  });

  it("a new workflow starts with one step", () => {
    expect(applyChanges([], FIRST_STEP)).toMatchObject([{ id: "step-1", inputs: [RUN], next: [], stops_run: true }]);
  });
});

describe("adding in the diagram", () => {
  it("goes on one line of a branch", () => {
    const base = BRANCH.map((each) => (each.id === "facts" ? { ...each, inputs: [output("draft", "draft"), result("draft", "title", "title")] } : each));
    const { steps } = addStep(open(base), { after: "draft", before: "facts" });
    expect(find(steps, "draft").next).toEqual(["step-1", "style"]);
    expect(find(steps, "step-1")).toMatchObject({ next: ["facts"], inputs: [output("draft")] });
    expect(find(steps, "facts").inputs).toEqual([output("step-1", "step-1"), result("draft", "title", "title")]);
    expect(find(steps, "style").inputs).toEqual([output("draft")]);
  });

  it("can be deleted again anywhere, and changes nothing", () => {
    for (const base of [LINE, BRANCH]) {
      const places = [
        { after: null }, ...base.flatMap(({ id, next }) => [{ after: id }, { after: id, branch: true }, ...next.map((before) => ({ after: id, before }))]),
      ];
      for (const place of places) {
        const { steps, added } = addStep(open(base), place);
        there(base, steps);
        expect(steps.flatMap(({ id }) => lostSources(steps, id)), JSON.stringify(place)).toEqual([]);
        expect(changesFrom(base, removeStep(steps, added)), JSON.stringify(place)).toBeNull();
      }
    }
  });

  it("is named after what it does, if that can be a name", () => {
    const first = addStep(open(LINE), { after: "check" }, { agent: "writer" });
    expect(find(first.steps, "writer")).toMatchObject({ agent: "writer", handler: null });
    expect(addStep(first.steps, { after: "check" }, { handler: "writer" })).toMatchObject({ added: "writer-2" });
    expect(addStep(open(LINE), { after: "check" }, { agent: "My agent" }).added).toBe("step-1");
  });
});

describe("connecting", () => {
  it("passes the output, unless told not to", () => {
    const base = [step("a"), step("b")];
    const steps = connect(open(base), "a", "b");
    expect(steps).toMatchObject([{ next: ["b"] }, { inputs: [output("a")] }]);
    expect(connect(steps, "a", "b")).toEqual(steps);
    expect(changesFrom(base, disconnect(steps, "a", "b"))).toBeNull();
    expect(find(connect(open([...LINE, step("c", [], null, { inputs: [] })]), "check", "c", false), "c").inputs).toEqual([]);
  });

  it("says why two steps can't be connected", () => {
    const steps = open(BRANCH);
    expect(whyNot(steps, "draft", "facts")).toBe("draft already leads to facts.");
    expect(whyNot(steps, "join", "draft")).toBe("draft already leads to join, so join can't lead back to draft.");
    expect(whyNot(steps, "facts", "facts")).toBe("A step can't lead to itself.");
    expect(whyNot(steps, "draft", "join")).toBe("");
  });

  it("gives a step that repeats for each item what it had before its line was taken away", () => {
    for (const inputs of [[], [output(ITEM)]]) {
      const steps = open([step("a", ["b"]), step("b", [], null, { inputs, repeats: { ...result("a", "items"), name: "" } })]);
      expect(connect(disconnect(steps, "a", "b"), "a", "b")).toEqual(steps);
    }
  });

  it("passes its output, a named result or nothing, in the same place and with the same name", () => {
    const received = (what: Parameters<typeof pass>[3], inputs: Source[]) => {
      const steps = open([step("a", ["b"]), step("b", [], null, { inputs })]);
      return find(pass(steps, "a", "b", what), "b").inputs;
    };
    const text = { name: "tone", value: "Be kind", step: null, artifact: null };
    expect(received({ result: "title" }, [output("a")])).toEqual([result("a", "title")]);
    expect(received({ result: "title" }, [output("a", "notes"), text])).toEqual([result("a", "title", "notes"), text]);
    expect(received("output", [text, result("a", "title", "a")])).toEqual([text, output("a", "a")]);
    expect(received("nothing", [output("a", "a"), text])).toEqual([text]);
    expect(received("output", [])).toEqual([output("a")]);
    expect(received({ result: "title" }, [text])).toEqual([text, result("a", "title", "a")]);
  });

  it("never makes a loop", () => {
    expect(connect(open(LINE), "check", "draft")).toEqual(open(LINE));
    expect(connect(open(BRANCH), "join", "draft")).toEqual(open(BRANCH));
    expect(connect(open(LINE), "draft", "draft")).toEqual(open(LINE));
  });

  it("adds nothing if the step repeats for a list from it", () => {
    const base = [step("a", ["m"]), step("m", ["b"], "a"), step("b", [], null, { repeats: result("a", "items", ""), inputs: [output("__loop__")] })];
    const steps = connect(open(base), "a", "b");
    expect(find(steps, "b").inputs).toEqual([output("__loop__")]);
    expect(lostSources(disconnect(disconnect(steps, "a", "b"), "a", "m"), "b")).toEqual(["repeats"]);
  });
});

it("stays right through many changes to random workflows", () => {
  let seed = 7;
  const random = (below: number) => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return Math.floor(seed / 65536) % below;
  };
  for (let run = 0; run < 300; run++) {
    const names = Array.from({ length: 2 + random(7) }, (_, n) => `s${n}`);
    let made = open(names.map((id) => step(id)));
    for (const [n, id] of names.entries()) for (const to of names.slice(n + 1)) if (!random(3)) made = connect(made, id, to);
    const base: StepValues[] = made.map(({ was: _, ...values }) => values);
    let steps = open(base);
    for (let change = 0; change < 20; change++) {
      const [one, other] = [steps[random(steps.length)]!.id, steps[random(steps.length)]!.id];
      const kind = random(4);
      if (kind === 0) steps = connect(steps, one, other);
      if (kind === 1) steps = disconnect(steps, one, other);
      if (kind === 2) steps = addStep(steps, random(4) ? { after: one, branch: !random(2) } : { after: null }).steps;
      if (kind === 3 && steps.length > 1) steps = removeStep(steps, one);
      there(base, steps);
      for (const each of steps) {
        expect(earlier(steps, each.id)).not.toContain(each.id);
        expect(steps.some(({ id, next }) => id === each.id && next.some((to) => earlier(steps, id).includes(to)))).toBe(false);
        if (each.inputs.length > 1) expect(each.inputs.map(({ name }) => name)).not.toContain("message");
        expect(new Set(each.inputs.map(({ name }) => name)).size).toBe(each.inputs.length);
      }
    }
    for (const { id } of steps) for (const to of canFollow(steps, id)) {
      const target = find(steps, to);
      if (find(steps, id).next.includes(to) || isFirst(steps, to) || target.inputs.some((from) => from.step === id)) continue;
      expect(disconnect(connect(steps, id, to), id, to)).toEqual(steps);
    }
  }
}, 30_000);

describe("removing", () => {
  it("connects the steps on both sides, without repeats", () => {
    const steps = removeStep(open(BRANCH), "facts");
    expect(find(steps, "draft").next).toEqual(["join", "style"]);
    expect(removeStep(steps, "style").map(({ next }) => next)).toEqual([["join"], []]);
    expect(find(steps, "join").inputs).toEqual([output("draft", "draft"), output("style", "style")]);
    expect(steps.flatMap(({ id }) => lostSources(steps, id))).toEqual([]);
  });

  it("gives a step that is now first the run's message", () => {
    const base = [step("a", ["b"]), step("b", [], null, { inputs: [] })];
    expect(removeStep(open(base), "a")[0]!.inputs).toEqual([RUN]);
    expect(removeStep(open(LINE), "draft")[0]!.inputs).toEqual([RUN]);
  });

  it("passes nothing on if it only set the order, and can't replace a named result", () => {
    const base = [step("a", ["b"]), step("b", ["c", "d"], "a"), step("c", [], null, { inputs: [] }), step("d", [], null, { inputs: [result("b", "x")] })];
    const steps = removeStep(open(base), "b");
    expect(find(steps, "a").next).toEqual(["c", "d"]);
    expect(find(steps, "c").inputs).toEqual([]);
    expect(lostSources(steps, "d")).toEqual(["message"]);
  });

  it("leaves what a step receives alone if that can't be changed here", () => {
    expect(find(removeStep(open(BRANCH), "facts", ["join"]), "join").inputs).toEqual(BRANCH[3]!.inputs);
    expect(find(addStep(open(LINE), { after: "draft" }, undefined, ["check"]).steps, "check").inputs).toEqual([output("draft")]);
  });
});

it("renaming changes everything that refers to a step, and keeps the names of parts", () => {
  const base = [step("draft", ["check"]), step("check", [], null, {
    repeats: { name: "", value: "draft.artifacts.items", step: "draft", artifact: "items" },
    inputs: [output("draft", "draft"), { name: "odd", value: "draft.artifacts.a.b", step: "draft", artifact: "a" }, {
      name: "say", value: "draft. Then", step: null, artifact: null }],
  })];
  const [draft, check] = renameStep(open(base), "draft", "write");
  expect(draft).toMatchObject({ id: "write", was: "draft", next: ["check"] });
  expect(check!.repeats!.value).toBe("write.artifacts.items");
  expect(check!.inputs.map(({ name, value, step }) => [name, value, step])).toEqual([
    ["draft", "write.text", "write"], ["odd", "write.artifacts.a.b", "write"], ["say", "draft. Then", null]]);
  expect(renameStep(open(base), "check", "x")[0]!.next).toEqual(["x"]);
});

describe("the order of steps", () => {
  it("is known on a branch that joins again", () => {
    const steps = open(BRANCH);
    expect(earlier(steps, "join").sort()).toEqual(["draft", "facts", "style"]);
    expect(earlier(steps, "facts")).toEqual(["draft"]);
    expect(canFollow(steps, "facts")).toEqual(["style", "join"]);
    expect(canFollow(steps, "draft")).toEqual(["facts", "style", "join"]);
    expect(canFollow(steps, "join")).toEqual([]);
    expect([isFirst(steps, "draft"), isFirst(steps, "join")]).toEqual([true, false]);
    expect(handlersAfter(steps, "draft")).toEqual(["join"]);
    expect(handlersAfter(steps, "join")).toEqual([]);
  });

  it("does not hang on steps that lead back to each other", () => {
    const steps = open([step("a", ["b"]), step("b", ["a"], "a"), step("c", ["gone"])]);
    expect(earlier(steps, "a")).toEqual(["b"]);
    expect(canFollow(steps, "a")).toEqual(["c"]);
  });
});

it("a source that may not have finished is lost", () => {
  const steps = setNext(open(LINE), "draft", []);
  expect(lostSources(steps, "check")).toEqual(["message"]);
  const repeated = open([step("a", ["b"]), step("b", [], null, {
    inputs: [{ name: "message", value: "__loop__.text", step: "__loop__", artifact: null }],
    repeats: { name: "", value: "gone.artifacts.x", step: "gone", artifact: "x" },
  })]);
  expect(lostSources(repeated, "b")).toEqual(["repeats"]);
  expect(lostSources(updateStep(repeated, "b", { repeats: null }), "b")).toEqual(["message"]);
});

it("nothing is changed in place", () => {
  const base = JSON.stringify(BRANCH);
  const steps = open(BRANCH);
  const shown = JSON.stringify(steps);
  addStep(steps, { after: "draft" });
  addStep(steps, { after: null });
  removeStep(steps, "draft");
  renameStep(steps, "draft", "x");
  setNext(steps, "draft", []);
  expect([JSON.stringify(BRANCH), JSON.stringify(steps)]).toEqual([base, shown]);
});
