# Local template setup

The public repository includes only the reusable `resume.cls`, retaining the original Trey Hunner copyright and permission notice. Personal resume text, contact links, preserved originals, and the generated working `.tex` template are ignored by Git.

This local workspace is already initialized. For a fresh checkout, place your trusted, reviewed document in `Latex.tex` and its unchanged class in `class.cls`, then run `python Programs/resume_maker.py --initialize-templates` from `Resume_Maker`.

Initialization expects the supplied template structure: `name`, `subtitle`, `address`, the five existing `rSection` headings, the seven skills categories, and the three project blocks in Recipe / JailMeet / HUE order. It copies originals byte-for-byte and extracts the four permitted replacement regions. It refuses to overwrite existing local configuration. Arbitrary resume templates are not supported.

Treat local `.tex`, `.cls`, and configuration files as trusted code/data. The application JSON is plain text and cannot override them. SHA-256 checks detect accidental changes to the protected local files; they are not a defense against someone deliberately modifying both files and their manifest.
