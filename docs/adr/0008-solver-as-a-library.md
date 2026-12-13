# ADR-0008: Solvers are a library; local mode by default, central mode optional

- **Status:** accepted
- **Date:** 2026-12-14

## Context
- **November's plan** ran every model in a solver service on the host, with frames sent over HTTP.
- **What happened:** all solvers now run inside the legacy bot on the CPU through OpenCV's DNN module: the captcha reader (three small networks voting), the figure tracker, the Violetta shuffle network, the entry-notice clicker and the rune model (YOLOv4, 244 MB, Git LFS). The host's rune service remains as a second mode.
- **Why:** a Lie Detector round has a 60 s budget and the trackers need every frame for bursts of about 6 s. Sending frames away was never used for them.
- **Measured 2026-12-14:** the bot process uses about 1.0 GB on each VM with every model loaded, next to about 4.7 GB for the game, on 8 GB VMs.
- **Training and research** live in a separate repository (simulators, datasets of recorded rounds, PyTorch).

## Decision
- **`solver` is a library:** frames in, answers or click targets out. Layering: `contracts < core < vision < solver < agent`.
- **Local mode is the default.** Models run inside the agent. Standalone always works this way.
- **Central mode is optional and chosen per solver in settings.** The same library runs as its own program on the host (`maple-solver`, the package's service wrapper); the orchestrator does not import it. An agent in central mode falls back to local when the service does not answer.
- **Which solvers may go central:** only ask-and-answer ones. Rune (one image in, arrows out) has an HTTP back end today. Captcha (a strip of frames in, text out) can gain one. The entry notice, the figure tracker and Violetta follow live frames and click within them; they stay local at any fleet size.
- **When central mode pays:** when instances times model memory competes with the host's RAM, when a model is too heavy for a CPU, or when models should be updated in one place. With two instances it does not.
- **Solvers never send input.** They return intents (an answer, a click target, "nothing yet"); the bot thread acts on them (ADR-0003).
- **Models** are exported ONNX files listed in a model manifest: file hash, the research commit that produced it, and its evaluation numbers. Large files are in Git LFS. A missing or unreadable model means "no model", never a crash.
- **Heavy models load in the background** at start, never on the bot thread.
- **The monorepo holds inference only.** Training code stays in the research repository.

## Consequences
- One fewer service to run; a standalone machine solves everything.
- Each agent pays the model memory. The numbers above are re-measured when a model is added.
- The solver contract (`maple_contracts.solver.v1`) describes central mode; only the rune route is built.

## Alternatives considered
- **A host service for everything:** frame shipping costs the trackers the time they need, and it breaks standalone.
- **A child process per solver:** copies of 4 MB frames across processes and process-lifecycle handling, for no measured gain; inference releases the interpreter lock.
