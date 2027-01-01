# Security policy

## Versions covered

Security corrections go into the latest release and the `main` branch. Older versions get none: update to the latest one.

## Report a flaw

Please do not open a public issue, discussion or pull request about a flaw. Report it in private on GitHub:

1. Open the [Security tab](https://github.com/janioanselmo/Omphys/security) of the repository.
2. Choose **Report a vulnerability**. Only the maintainers see what you write.

If that button is not there, open an issue that says only that you have a flaw to report, without any detail.

Useful in a report: the version (`omphys --version`), how it was installed, the operating system, what an attacker could
do, and the smallest file or steps that show it. Please use a harmless example.

## What to expect

Omphys is maintained by a small team in its own time, so there is no promised time for an answer or a correction. A
report that is confirmed is corrected in a new release, and the release notes say so. You are credited if you want to be.
There is no reward programme.

## Models from other people

**Treat a model from somebody you do not know as you would treat a program from them.** Omphys is not a sandbox.

- The expressions of a model are not Python: Omphys reads them with its own parser, and the tests check that a model file
  cannot run code through them or through the tags of YAML.
- A model also names other files (meshes, CAD, FreeCAD documents) and settings of the solver. They are read by large
  programs written in C, C++ and Python (Gmsh, OpenCASCADE, HDF5, VTK, PETSc, FreeCAD), which were not made for hostile
  files. Omphys does not isolate them.
- A model can ask for more memory or time than the computer has.
- All of this holds for the whole folder that comes with a model, not only for the model file.

Read the model file first: it is text. If you must run one that you do not trust, use a container or a virtual machine
without your files and without a network. For example, with the model alone in the current folder:

```bash
docker run --rm --network none -v "$PWD":/work ghcr.io/janioanselmo/omphys omphys run model.yaml
```

## Dependencies

A weekly job looks up the locked packages in the [OSV](https://osv.dev) database. The flaws of high severity that remain
open, each with its reason and a date, are in [`osv-scanner.toml`](osv-scanner.toml).
