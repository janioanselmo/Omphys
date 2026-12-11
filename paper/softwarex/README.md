# SoftwareX: plan B to JOSS (draft for the author's review)

Status: **draft, not submitted.** Prepared on 2026-12-11 after the author's decision of
the same day: JOSS needs six months of public history (the repository was created on
2026-12-06), so JOSS is planned for about June 2027, and SoftwareX (Elsevier) is studied
as plan B.

Files:

- `main.tex`: the manuscript in the structure of a SoftwareX *Original Software
  Publication* (OSP), written on the standard `elsarticle` class (TeX Live / MiKTeX; the
  class is not copied here). Before submitting, move the text into the official OSP
  template (Word or LaTeX) downloaded from the
  [Guide for Authors](https://www.sciencedirect.com/journal/softwarex/publish/guide-for-authors):
  the journal only considers papers written on its template.
- `references.bib`: copy of `paper/paper.bib` from PR #202 (branch
  `docs/paper-submission-revision`), with the Omphys entry turned into a `misc` entry for
  `elsarticle-num`. Keep it in sync with `paper/paper.bib`.

Facts and numbers are those of `paper/paper.md` as revised in PR #202, which names the
file each number comes from. `TODO(author)` and `[CONFIRM]` (red in the PDF) mark what
only the authors can confirm.

Build (the PDF is not committed):

```bash
cd paper/softwarex && latexmk -pdf main.tex
```

Size of the draft (abstract + body + captions, without metadata table, listings and
references): about 1,850 words, against the 3,000-word limit; 1 figure (limit 6).

## 1. How the requirements were checked

The SoftwareX Guide for Authors and the ScienceDirect pages return HTTP 403 to automated
reading, so the guide itself could **not** be read for this draft. The requirements below
come from:

- Elsevier files read directly: the SoftwareX *software-update* template, version 6,
  March 2026 ([docx](https://legacyfileshare.elsevier.com/promis_misc/softwarex-software-update-template.docx)),
  which states the rules shared with the OSP template (GitHub only, README.md and licence
  file, C1–C8 metadata); the
  [SoftwareX review form](https://legacyfileshare.elsevier.com/promis_misc/softwarex-reviewer-form.pdf);
  the [Software Impacts OSP template](https://legacyfileshare.elsevier.com/promis_misc/SIMPAC_Article_Template.pdf)
  (sister journal, same C1–C9 table); and Elsevier's
  [APC price list](https://legacyfileshare.elsevier.com/els_com_pricing/article-publishing-charge.xlsx)
  (dated 02-Dec-2026).
- A requirement list extracted from the guide on 2026-02-22 by another project
  ([SegAuditSegCI, `docs/SOFTWAREX_REQUIREMENTS.md`](https://github.com/nitishsanghi/SegAuditSegCI/blob/main/docs/SOFTWAREX_REQUIREMENTS.md),
  with page numbers of the guide) and a published OSP
  ([C-SFRAT, SoftwareX 17 (2022) 100909](https://doi.org/10.1016/j.softx.2021.100909)) for
  the section order. **These are secondary sources: confirm each item marked
  "(secondary)" on the guide before submitting.**

## 2. Requirements and where Omphys stands

Legend: **met**; **author** (only the authors can do or confirm it); **not met** (work in
the repository or the manuscript is needed); **verify** (the rule itself must be confirmed
on the guide).

| # | Requirement | Source | State |
|---|---|---|---|
| 1 | Article type *Original Software Publication* (first publication of the software); *Software Update* is only for software already published in SoftwareX | update template; SegAudit SX-003 (secondary) | met (OSP) |
| 2 | Use the journal's OSP template (Word or LaTeX); papers that deviate widely are desk-rejected | update template | **author**: move `main.tex` into the official template |
| 3 | At most 3,000 words (abstract, text, captions, footnotes; not title page, metadata tables or references) | SegAudit SX-004 (secondary); several other SoftwareX checklists | met (~1,850) – **verify** |
| 4 | At most six figures | SegAudit SX-005 (secondary) | met (1) – **verify** |
| 5 | Abstract: template asks ca. 100 words; guide caps at 250 | update/Software Impacts templates; SegAudit SX-006 | met (113) |
| 6 | Keywords: at most six (template) / 1–7 (guide) | templates; SegAudit SX-007 | met (6) |
| 7 | Sections: Motivation and significance; Software description (architecture, functionalities); Illustrative examples; Impact; Conclusions | C-SFRAT (published OSP); third-party summaries | met |
| 8 | Code metadata table C1–C9 (version, GitHub link, reproducible capsule, licence, VCS, languages, requirements, docs, support e-mail); left column unchanged | update template (C1–C8); Software Impacts template (C1–C9) | met, except **author**: C9 support e-mail; C3 capsule optional |
| 9 | Optional software metadata table (executables) | C-SFRAT (2022) | not included (Omphys ships no binaries besides the WSL installer) – **verify** whether the current template still has it |
| 10 | Code in a **public GitHub repository** ("We only accept GitHub repositories within Metadata Tables"); SoftwareX forks it to its own organisation on acceptance | update template | met (`janioanselmo/Omphys`) |
| 11 | Repository has a well-documented `README.md` **and a `Licence.txt` / `LICENSE.txt` file**; "Your paper will be returned if these are missing" | update template; SegAudit SX-011 | **not met (literally)**: the file is `LICENSE` (GitHub detects BSD-3-Clause). Either add `LICENSE.txt` or ask softwarex@elsevier.com whether `LICENSE` is enough |
| 12 | Source code under `repo/src` | SegAudit SX-012 (secondary) | **not met (literally)**: monorepo, `core/src` and `modules/*/src` – **verify** the rule; explain the layout in the cover letter |
| 13 | OSI-approved / pre-approved open-source licence | update template | met (BSD-3-Clause) |
| 14 | Licensing terms "mentioned in each source file" (review form, question 9) | review form | **not met**: no SPDX header in the 190 `.py` files under `src` (one-line `SPDX-License-Identifier: BSD-3-Clause` header would fix it) |
| 15 | Documentation, user manual, installation guide, tests with automated procedure, stated environment and dependencies (review form) | review form | met (docs site, theory manual, CI with unit and FEM integration tests) |
| 16 | Impact evidence: new research questions, improved pursuit of existing ones, **uptake inside or outside the intended community**, commercial use | review form | **author**: today only the authors' own use; add courses, theses, external users if any |
| 17 | Software cited in the references with persistent identifier | SegAudit SX-018 | met (Zenodo DOI) |
| 18 | CRediT statement, declaration of competing interest, funding, data availability statement | SegAudit SX-009, SX-017, SX-021, SX-022 (secondary) | drafted – **author** confirms |
| 19 | Generative AI declaration (section before the references) when AI was used beyond language editing; AI cannot be an author | SegAudit SX-023, SX-024 (secondary) | drafted – **author** confirms wording and model versions |
| 20 | Submission declaration: not published previously and not under consideration elsewhere | SegAudit SX-020 (secondary) | met **as long as no JOSS paper exists or is under review** (see §4) |
| 21 | LaTeX path: upload the PDF and the full source ZIP in Editorial Manager | SegAudit SX-028 (secondary) | **author**, at submission |
| 22 | Highlights file | one third-party checklist ([PackLab](https://github.com/MartinPdeS/PackLab/blob/main/docs/manuscript/softwareX/SUBMISSION_CHECKLIST.md)) | **verify**; not drafted |
| 23 | Minimum age, public history, number of users or releases (like JOSS's six months) | none of the sources above | **no such rule found** – **verify** on the guide |

Peer review: single-anonymized, at least two reviewers (SegAudit SX-025, secondary).
Review times: the journal's [Insights page](https://www.sciencedirect.com/journal/softwarex/about/insights)
was not readable (403); **verify** there.

Preprints: Elsevier lets authors share a preprint "anywhere at any time"
([sharing policy](https://www.elsevier.com/about/policies-and-standards/sharing)); JOSS
does not count a preprint as prior publication
([JOSS, preprint policy](https://joss.readthedocs.io/en/latest/submitting.html)). An
arXiv preprint is therefore compatible with both.

## 3. Article publishing charge (APC)

SoftwareX is fully open access (CC BY). Elsevier's price list of 02-Dec-2026 gives
**USD 1,920 / EUR 1,750 / GBP 1,540, excluding taxes**
([article-publishing-charge.xlsx](https://legacyfileshare.elsevier.com/els_com_pricing/article-publishing-charge.xlsx),
row "2352-7110 SoftwareX, Full Open Access"). Older figures quoted on other sites (USD 760,
1,460) are out of date.

Waivers and coverage:

- **CAPES–Elsevier agreement**: covers the APC "exclusively ... for Elsevier hybrid
  journals", for articles accepted from 2026-01-01 to 2028-12-31 with a corresponding author
  from an institution in the CAPES Journals Portal
  ([Elsevier, agreement with CAPES](https://www.elsevier.com/open-access/agreements/capes)).
  SoftwareX is full open access, not hybrid, so it is **most likely not covered**;
  **author**: confirm with the UFSC library (BU) or CAPES.
- **Research4Life**: countries with GNI above US$ 1 trillion are not eligible
  ([Research4Life criteria](https://research4life.org/access/criteria)); Brazil is
  therefore not eligible (inference from Brazil's GNI; the country list was not read).
- Otherwise the APC would come from a grant (CNPq 311610/2025-0, FAPESC TO 2024TR002224 or
  TO 2024TR002638, if their budgets allow publication costs: **author**) or from an
  Elsevier waiver request at submission (case by case; not verified).

JOSS charges no APC.

## 4. Compatibility between SoftwareX and JOSS

- **JOSS** has no written rule against software already described in another journal; it
  asks authors to declare related publications "published, in review, or nearing
  submission" ([JOSS, submitting](https://joss.readthedocs.io/en/latest/submitting.html)).
  In practice its editors question such submissions and accept them only for a clearly
  new version:
  - MODULO, published in SoftwareX in 2020: the editor asked for the difference; it went
    ahead as a full Python rewrite and was asked to change its name to avoid confusion
    ([joss-reviews #6208](https://github.com/openjournals/joss-reviews/issues/6208)).
  - pyOMA: rejected by JOSS, then published in SoftwareX; the rewritten pyOMA2 (new
    repository) was later accepted by JOSS
    ([#7293](https://github.com/openjournals/joss-reviews/issues/7293),
    [#7656](https://github.com/openjournals/joss-reviews/issues/7656)).
  - VibratoScope declared a planned SoftwareX paper; the editor asked "what is the purpose
    of the JOSS paper if you are planning on publishing in SoftwareX also?" and the
    submission was closed as rejected after a scope query
    ([#8229](https://github.com/openjournals/joss-reviews/issues/8229)).
- **SoftwareX** requires that the work was not published before and is not under
  consideration elsewhere (secondary source, row 20). After a JOSS paper on Omphys 0.x,
  a SoftwareX OSP on the same software would most likely be refused as prior publication;
  SoftwareX's *Software Update* type only applies to software first published in SoftwareX.

Conclusion: **one software paper per version of Omphys.** Publishing in both is only
realistic as SoftwareX now and JOSS much later for a substantially new major version
(for example 1.0 with fluid flow and the graphical front end), and even then with
the risk of a scope query. Submitting to both at the same time is not acceptable.

## 5. Recommendation (for the author to decide)

**JOSS in June 2027 as the main route; SoftwareX only if an indexed paper is needed before
mid-2027 and the APC is funded. Not both for the same version.**

Reasons:

1. **Cost.** JOSS is free; SoftwareX costs USD 1,920 and the CAPES agreement most likely
   does not cover it (§3).
2. **Fit.** The JOSS draft (PR #202) is ready and follows JOSS's format; JOSS's open,
   checklist review rewards exactly what Omphys has (tests, CI, documentation,
   verification). SoftwareX reviewers weigh *impact and uptake* heavily (review form,
   question 1), and today the evidence is the authors' own use (row 16): that is the
   weakest part of a submission now, and it grows by June 2027.
3. **Timing.** JOSS's six-month rule is met from 2026-12-06 + 6 months ≈ 2027-06-07 (the
   repository was created and made public on 2026-12-06; JOSS also requires development
   spread over that period, which continuous work until June provides). SoftwareX has no
   such rule as far as the sources show (row 23), so it could be submitted in weeks.
4. **Indexing.** SoftwareX has a Journal Impact Factor (Web of Science); JOSS has none
   (**verify** both journals' current Scopus/Web of Science status and Qualis stratum). If a programme evaluation (CAPES/Qualis, a thesis
   or grant report) needs an indexed journal paper before mid-2027, that is the case for
   SoftwareX now.
5. **Meanwhile.** JOSS accepts co-publication of a science or methods paper: an
   application paper (for example the pulsed-electric-field Petri dish comparison, once its
   data are public) in a domain journal does not block JOSS, and would itself become the
   evidence of research use that both journals ask for.

If the author chooses SoftwareX, do first: rows 11 (`LICENSE.txt`), 14 (SPDX headers),
12 (ask about the `src` layout), 8 (support e-mail), 16 (impact evidence), 2 (official
template), then the `TODO(author)` items in `main.tex`; and record in the JOSS plan that a
later JOSS paper would need a substantially new version.
