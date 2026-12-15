# Where should we talk?

When several people each build with their own coding agent, the work can move faster than anyone's picture of it. Two branches turn out to touch the same files, and you find out at merge time. That was the situation the first README described on 25 September 2026: [hackathons and other fast, AI-assisted team builds](https://github.com/blackmath88/observstory/commit/0157d86) where "each contributor may be working in a separate coding-agent loop". The question it asked was plain. What changed, who is working on what, and where are parallel efforts colliding?

## Why I noticed

I work in change management at a university. I spend much of my time on the gap between what a team believes is happening and what is actually happening, and the person who closes that gap by hand becomes the integration layer. Observstory moved that job from a person to a model of the repository. I'm describing my own motive here. The commit history doesn't prove it.

## One day, many turns

Almost the whole first version was built on 25 September: 43 commits on that day alone, from a README to a dogfooded GitHub Action. The commit prefixes record the method. A [production brief for Claude](CLAUDE_DOUBLE_DIAMOND.md) asked for a Double Diamond process, so the history reads discover, define, develop, deliver. It also records an early product claim I tried to hold on to: Observstory is a typed shared project state, not a generic GitHub dashboard.

Three decisions shaped what followed.

- **The snapshot is the boundary.** The Project Map never draws GitHub objects directly. A compiler turns a typed snapshot into a scene of zones, groups and edges, with no hand-authored coordinates. A radar and a timeline were prototyped, and the experiment results selected the radar plus an agent surface. The Project Map came later the same day.
- **Evidence beats my first guess.** A precision study on six real repositories led to a base-aware overlap rule and a correction to the self-observation. Dogfooding exposed an ignore-pattern bug. Declared collaboration state was added later that day, with check-ins and a mission rail, and its cues keep what was declared apart from what was observed.
- **The map is one projection.** The same day a [vision note](docs/vision-semantic-ui-compiler.md) reframed the tool. It was no longer a dashboard that would collect more widgets. It was a semantic UI compiler: *state belongs to the project, form belongs to the projection*. The [Semantic UI Playground](docs/ui/semantic-ui-playground.md) let a person change a project's shape and see the map recompile. [Paratext](https://github.com/blackmath88/paratext-demo) had published a near-identical sentence about text on the same day and called Observstory an independent arrival at it.

Here the family story needs a caveat. The README of the first commit knows nothing of Paratext or semantic UI. The principle was added after the first working build, later the same day. I'd call it a recognition more than a derivation.

## Afterwards

After 28 September the repository went quiet, apart from a header commit on 16 October. On 31 October it was reopened for a [frontend rewrite plan](docs/plans/OBSERVATORY-REWRITE.md): an Observatory workspace, Project Knowledge, and a Project Memory with versioned history. That plan is explicit that it is not a release approval, and the README still calls the older Project Map the default. An open pull request in this repository is a pilot for refreshing the Observatory on an owned host without Actions. Whether it is current or stalled is not something this essay can tell you. Check the PR.

## The larger question

Observstory answers *where should we talk?* Its input is evidence: branches, pull requests, declarations. It has no input for the question a person asks while looking at the map. Blackboard and the rest of the family begin from that gap, and Blackboard's [research chronology](https://github.com/blackmath88/blackboard-nextgenui/blob/main/pilot/teenage-wasteboard/CLAUDE-REVIEW.md) picks up the story. The open question I keep is whether a map that only observes can ever be told which part of itself matters now.

---

*Last revised 2026-12-15. History gives context; it does not approve plans or authorise actions. Links point only to sources this repository's audience can open.*
