# Development status

This branch contains the current firmware source and host-side validation work. It does not replace an existing release or establish that fresh images have passed on all boards.

Recent changes cover board configuration, capability reporting, event framing, ESP image semantics, firmware artifact validation, dependency pins and license records. Fresh six-board builds and physical bring-up remain pending. The build tooling is being prepared separately; no new firmware binaries are supplied by this source checkpoint.

The main branch's existing CI updates a rolling prerelease. This checkpoint uses a development branch so that publication does not trigger those main-only release-upload steps.
