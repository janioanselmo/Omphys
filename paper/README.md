# JOSS paper (draft)

`paper.md` and `paper.bib` are the draft of the paper for the
[Journal of Open Source Software](https://joss.theoj.org/) (roadmap, phase 4). The format
follows the [JOSS paper guide](https://joss.readthedocs.io/en/latest/paper.html): YAML
header, sections Summary, Statement of need, State of the field, Software design,
Research impact statement and AI usage disclosure, 750 to 1750 words.

Preprint: published on Zenodo on 2026-12-13,
[10.5281/zenodo.25166745](https://doi.org/10.5281/zenodo.25166745) (all versions:
10.5281/zenodo.25166744). The PDF is the neutral preprint built from the LaTeX artifact of
`paper.yml` (`paper.preprint.tex`), not the JOSS draft. Submission plan: JOSS around June
2027 (6-month public history rule; decision of the author, 11/12/2026); arXiv only if an
endorser is found (decision of 12/12/2026).

The published preprint describes 1.0.0. `paper.md` is now the draft of its next version, for
1.4.0: before publishing it, 1.4.0 must be on PyPI and Zenodo, `Omphys2026` in `paper.bib`
needs the version DOI, and the authors must confirm the AI usage disclosure and the text.

Rules for editing:

- Every number in the paper comes from the repository and the paragraph names the file
  (`docs/theory/*.md`, `benchmarks/validation/heat_plate_reference/README.md`). When a
  number changes there, change it here.
- A BibTeX entry goes in only with a DOI resolved at <https://doi.org> (or, for software
  without one, the project's own URL). Anything not confirmed is marked `TODO(author)`.
- `TODO(author)` marks what only the author can fill in (ORCID, affiliation, funding,
  research impact, AI disclosure wording); search for it before submitting.

## Build the PDF

### With Docker (locally)

From the repository root (Linux, macOS or WSL2):

```bash
docker run --rm \
    --volume "$PWD/paper:/data" \
    --user "$(id -u):$(id -g)" \
    --env JOURNAL=joss \
    openjournals/inara
```

This writes `paper/paper.pdf` (ignored by git: do not commit it).

### With GitHub Actions

The workflow `.github/workflows/paper.yml` runs the
[Open Journals PDF Generator](https://github.com/openjournals/openjournals-draft-action)
on every pull request or push to `main` that changes `paper/`, and on demand
(Actions → Paper → Run workflow). Download `paper.pdf` from the run's artifacts.

The action is pinned by commit SHA (ADR 0016), but it runs the Docker image
`openjournals/inara:latest`, which the action itself does not pin; the draft PDF can
therefore change slightly when Open Journals updates the image.

## Count the words

```bash
python -c "import re;t=open('paper/paper.md',encoding='utf-8').read().split('---',2)[2];print(len(re.sub(r'<!--.*?-->','',t,flags=re.S).split()))"
```

(Body without the YAML header and the HTML comments; 1557 words on 2026-12-09, 1729 on
2026-12-11 with the tables and acknowledgements; 1749 on 2026-12-12 with ADRs
0042–0049 and `discretization.quadrature_degree`, after trimming to stay under 1750. 1745 words on 2026-12-28,
updated to release 1.4.0.)
