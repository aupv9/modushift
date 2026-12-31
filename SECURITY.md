# Security policy

## Report a vulnerability

Please do not open a public issue. Use [private vulnerability reporting](https://github.com/aupv9/modushift/security/advisories/new) and include the version, the steps to reproduce and the impact.

## Supported versions

Only the latest release is supported. Fixes are made on `main` and are part of the next release.

## Scope

ModuShift treats scanned projects and report files as untrusted. Examples of vulnerabilities:

- Code from a scanned project is executed
- Files outside the declared module directories are read
- Existing files are overwritten
- Literals, source code or absolute paths appear in an artifact or an error message
- A crafted report injects markup into the Markdown output

The bundled analyzer is trusted and is not sandboxed. If you scan code you do not trust, also run ModuShift with restricted permissions and without network access.
