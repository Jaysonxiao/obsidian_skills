# Official Obsidian skills integration

Official repository: https://github.com/obsidianmd/obsidian-skills

Optional installation from Codex marketplace:

```bash
codex plugin marketplace add obsidianmd/obsidian-skills
```

Then install the Obsidian plugin from the Codex plugin directory, or install skills with:

```bash
npx skills add https://github.com/obsidianmd/obsidian-skills
```

For this workflow prioritize the official `obsidian-markdown` skill. Its guidance covers YAML Properties, wikilinks, embeds and callouts. `obsidian-bases` and `json-canvas` are optional future enhancements, not required for phase one. Do not copy official source into the Writer Skill. The official skill does not implement the repo registry, Git Diff, manual approval or publisher; Writer remains the only publishing authority.

Without official skill installed, follow basic Obsidian Markdown conventions: standard Markdown, valid YAML frontmatter, `[[note]]` internal links and optional `> [!note]` callouts. Validate links manually before apply. Avoid generating unsupported syntax. Do not call the official Obsidian CLI unless independently installed and authorized; filesystem-based publishing works without it.
