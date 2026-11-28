# GestureCraft

Adaptive, camera-based gesture control that makes Minecraft playable for
people with limited hand mobility. AME434 course project.

| Part | Folder | Owner |
|---|---|---|
| Vision & ML: MediaPipe hand tracking, k-NN gesture classifier, accuracy testing | [`vision/`](vision/) | Jerry Chen |
| Game & context engine: Fabric mod, context resolver & rule table | _to be added_ | Alex Holstein |
| UX & evaluation: overlay & settings UI, testing and analysis | _to be added_ | Mikel |

The vision module streams recognized gestures over a local socket. The
format is documented in [`vision/docs/INTERFACE.md`](vision/docs/INTERFACE.md).
