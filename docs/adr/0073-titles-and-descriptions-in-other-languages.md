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
- The messages of the checks stay in English until there is a decision about them.
