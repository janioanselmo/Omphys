# ADR 0073: The interface in other languages, with each module bringing its own texts

- **Status:** Accepted (Jânio, 2026-12-28)
- **Date:** 2026-12-27

## Context

The graphical interface is to be in Portuguese as well as in English. It has no list of
physics: the names of the conditions, the sources and the fields, and their help, come from the
installed modules through the complete schema (ADR 0036). A module made elsewhere must be able to
be translated without a change here, and whoever uses only the command line must not pay for it.

## Decision

The English text in the code is the key of its translation. Each package has a folder
`locales` with a file for each language, `pt_BR.json`, an object `{English text: translation}`:

- a module names its folder in the manifest, `locales="omphys_heat:locales"`; the core has its own;
- `model_schema(modules=True, language="pt_BR")` puts the titles and descriptions of these files
  in the schema. Without `language` no file is read. The English title joins the synonyms, so a
  search finds a condition in both languages;
- the interface has one file for its own texts, given to Qt's `tr()` by a `QTranslator`, and to
  the part without Qt by a `tr()` of its own.

What has no translation is shown in English. The names in the model file, the units, how numbers
are read and written, and the messages of `omphys validate` do not change with the language.
The language is that of the system or the one chosen in *View*, from the next start; a language
still incomplete is only used when it is chosen.

A text changed in English no longer finds its translation, and is shown in English rather than
with a translation that says something else. The tests refuse such orphans, and report how many
texts are not translated yet.

## Alternatives considered

- **Qt's `.ts` and `.qm` files, or gettext:** need a compile step in the build, and the modules
  and the core do not depend on Qt. The interface has no plurals that would need them.
- **Translations declared beside each title in Python:** every use would load all the languages,
  and the declarations of a physics would be hard to read.
- **All translations in the interface:** it would need a list of all physics, against the rule
  that a module needs no change elsewhere.
- **Identifiers as keys instead of the English text:** a change of the English text would keep an
  old translation without anyone noticing.

## Consequences

- A module is translated by adding one file and one line of its manifest.
- The same English text has one translation in a package. Two modules may each have it; the
  tests check that they agree.
- Correcting an English text means correcting the key in the files too.
- The messages of the checks stayed in English at first; see the addendum.

## Addendum (2026-12-28): the messages of the checks in the interface

Jânio decided on 2026-12-28 that the messages of the checks are translated too, after the new
window. How it is done was chosen by the main session under his standing approval of technical
choices; he has not reviewed this design.

- The core and the modules keep writing finished sentences in English, and `omphys validate`,
  what the engine writes and the API do not change. Only the interface shows them in another language.
- Beside `pt_BR.json`, a package may have `pt_BR.messages.json`, with a translation of each kind
  of sentence: `"region {0} has no material": "a região {0} não tem material"`. A place says what
  may stand in it (`{1:names}`, `{2:value}`, `{1:said}` for a message inside another).
- The interface recognises the whole sentence and copies what stands in the places. A sentence
  that is not known, or that is known only in part, is shown in English, never half translated. Of
  two translations that read it in different ways, the one with more fixed words is used; with two
  as good, the sentence stays in English.
- The names of the results, which the schema does not have, are in the same files.
- It is the last step before showing: what reads a message to know what it is about, and the
  comparison of repeated messages, use the English one, which stays in the tooltip.
- A test looks for each piece of these sentences in the code and in the libraries whose errors
  the check passes on, and fails with the file and the line when one is not there any more.

The alternative is for the core to give the template and its values apart. It is sounder, since
nothing has to be recognised, but it means changing the several hundred places of the core and
of all the modules that write a message, and the interface of the modules made elsewhere. The
files of this addendum would be used by it as they are, so it can still be done later.

## Addendum (2026-12-31): the messages of a run

The errors, the warnings and the notes of a run follow the same rule: the engine, the terminal and
the manifest keep them in English, and the window translates what it shows of them, in the log, in
the check of the mesh, in the sweeps and in the uncertainty studies.

- A message of a run is often several sentences put together. Each may have its own translation;
  the whole is shown in English when one of them is not known.
- New kinds of places: `sets`, `list`, `where` and `point`. `text` takes one sentence only and
  `file` stops at `; `, so that neither takes an English sentence of the program for its value.
- Lines of another program, indented below a message, are kept as they came.
- `scripts/run_messages.py` reads the code of the core and of the modules, puts together an
  example of each message that a run may show, and gives it to the translator of the window. A
  test fails for each example that stays in English, whether its translation is missing or its
  places do not take what the code puts there.
- What this reading does not follow, such as a text that comes back from a function of a solver,
  is caught by a second test: a text of four words or more in the folders of the engine must be in
  a message found, in a translation or in a short list of texts that no user reads in a run.
