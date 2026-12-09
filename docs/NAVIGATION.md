# Navigation model: one terrain, several lenses, three depths

Status: proposal. Nothing in the app has changed yet.
Interactive prototype (built on the real `storage/tech/specifics.json` and `storage/research/report.json`):
the "Defense platform navigation" canvas in Claude artifacts.

## Purpose

The platform answers one question: **where is defense innovation happening, and who is capturing it?**
It then proves the answer, record by record. People come to do four things:

| Job | Question | Where it happens |
|---|---|---|
| Orient | What is moving? Where are the money, the inventions and the new companies going? | Brief, Explore landscape |
| Investigate | Tell me about counter-drone, or about Anduril. | Inspector, then full page |
| Shortlist | Who could build this? Keep what I care about. | Pinned / workspace |
| Verify | Show me the record and the source text before I cite it. | Evidence ladder |

Today's two tabs ("Research" and "Tech & Companies") are organized by data type. The proposal organizes
them by these jobs instead.

## Navigation principles (taken from the Heatwise navigation, nothing else)

1. **A stage you never leave.** The landscape stays on screen, and details open beside it in an inspector.
2. **Zoom, don't jump.** Depth is a zoom level: landscape → area → technology → company → record → source.
   A breadcrumb trail shows the current depth.
3. **Selecting is not leaving.** A click selects and inspects. Opening the full page is a separate, deliberate step.
4. **Lenses repaint the same ground.** Money, Invention and New entrants re-rank the same tiles. Later lenses:
   Gap (section D), Priorities (F) and Movement (E).
5. **Your location is always visible.** The URL holds the whole view, for example
   `/explore?lens=money&area=directed_energy&tech=counter_uas&inspect=company:818`.
   Back steps out one level, and any view can be shared.
6. **Search takes you there.** One ⌘K box for technologies, companies, PIIDs, agencies and missions.
   A result takes you to its place on the terrain instead of to a results page.

## Surfaces

- **Brief** (today's Research page): the guided tour. Add a sticky A–G outline. Each section gets an
  "Explore this" door that opens Explore with the matching lens and zoom (E opens directed energy).
- **Explore** (replaces Tech & Companies): a tile grid of technology areas, then the specific technologies
  inside an area (the `area` → `technology` hierarchy already in `config/tech_areas.yaml`). It has a lens
  switcher, a breadcrumb trail and the inspector.
- **Pinned**: pins and recently viewed items first, then supplier shortlists (`SupplierShortlist.tsx`) and exports.

## Every entity has three depths

| Depth | Form | Behavior |
|---|---|---|
| 1. Chip | Inline name plus cohort tag | Hover shows a preview; click opens the inspector. Every name in every table is a chip. |
| 2. Inspector | Side panel (a bottom sheet on a phone) | Key figures, leaders and new entrants, related entities, Pin, and a link to the full page. |
| 3. Page | Stable URL | The deep dive. `CompanyProfile` and `AwardDetail` already fill this role. |

Entity types: area, technology, company, award, other transaction, patent, agency, mission.
A small registry gives each type `fetch`, `Chip`, `Inspector`, `Page` and `route`, so a new type gets all three depths at once.

## Evidence ladder

Claim → figure → records → source text (with the matched words highlighted, as `mark.evidence` already does).
This is the Orange Book principle ("never confuse the published fact with our interpretation of it")
applied to navigation: any number is at most three clicks from its source.

## Build order

**Phase 0: quick wins (no new architecture)**
- `pages/Research.tsx`: make company names in `CompanyPortfolios` link to their company page, and
  technology-area names in `TechMixTable` and `Gap` link to that area (Phase 0: the Tech & Companies
  page filtered to it; later `/explore?area=…`).
- Give the open technology view in `components/TechSearch.tsx` (`TechView`) its own route,
  `/tech/:key`, instead of keeping it in component state.
- Add a sticky A–G section outline to the Research page (sections already have `id`s and `scroll-mt-20`).
- Add a global ⌘K palette in `Layout.tsx` over `specificsApi.index()` and the company search.

**Phase 1: the shell**
- A `Breadcrumbs` component that builds the trail from route and query state; remove the hard-coded back links.
- An `Inspector` panel controlled by the `?inspect=type:id` query parameter (`hooks/useQueryState.ts` already exists).
- `entities/registry.ts`: one entry per entity type, plus an `EntityChip` component used everywhere a name is rendered.

**Phase 2: Explore**
- A landscape tile grid at `/explore`, reading `specifics.json`, aggregated by area and ranked by lens.
- Lenses: money (`value_recent`, `value_growth`), invention (`patents_recent`, `patent_surge`) and
  entrants (`new_entrants`, `new_entrant_value_share`). Then the Gap and Priorities lenses, using
  `report.gap` and `/api/tech/missions`.
- Brief → Explore doors on each section.

**Phase 3: workspace**
- Pins and recently viewed items in localStorage, then shortlists and exports.
