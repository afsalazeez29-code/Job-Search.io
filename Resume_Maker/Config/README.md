# Private local configuration

Run initialization once after providing the trusted original templates. The resulting JSON files are private and ignored by Git:

- `candidate_profile.json`: original name, contacts, hyperlinks, education, certification, filename prefix, and project spacing.
- `projects.json`: exact original LaTeX blocks and text expectations for the three projects.
- `skills_catalog.json`: approved skills in the seven fixed categories; the initial catalog comes directly from the supplied template. The MERN headline label requires MongoDB, Express.js, React.js, and Node.js in the catalog.
- `settings.json`: protected-file SHA-256 hashes, original Letter page dimensions and margins, overflow tolerance, and compiler timeout.

Review the skills catalog yourself before adding or removing confirmed skills. Inputs must use catalog spelling and the correct category. Editing the catalog does not alter design or project content. Free-text summaries and role titles still require manual factual review: the program does not judge professional claims or job relevance.

Do not edit protected content just to fit a resume. Restore the original file if a checksum fails. A deliberate future change to permanent information requires a separate reviewed update to both the source/configuration and its manifest. Initialization never silently replaces existing configuration.
