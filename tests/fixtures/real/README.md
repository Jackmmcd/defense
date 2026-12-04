# Real source fixtures

These files are **real** U.S. Department of War daily contract announcements: U.S. government
works, retrieved unmodified as the original archived bytes from the Internet Archive on
2026-11-19. They are used as parser regression tests.

| File | Announcement | Archive snapshot |
|---|---|---|
| `article_4552684.html` | Contracts for July 22, 2026 | https://web.archive.org/web/20260805125142id_/https://www.war.gov/News/Contracts/Contract/Article/4552684/contracts-for-july-22-2026/ |
| `article_4554053.html` | Contracts for July 23, 2026 | https://web.archive.org/web/20260810141643id_/https://www.war.gov/News/Contracts/Contract/Article/4554053/contracts-for-july-23-2026/ |
| `article_4556787.html` | Contracts for July 27, 2026 | https://web.archive.org/web/20260811034439id_/https://www.war.gov/News/Contracts/Contract/Article/4556787/contracts-for-july-27-2026/ |

Real-world structures they cover, none of which the synthetic fixtures had:

- the whole page wrapped in a DNN `<form>` element;
- a small-business `*` placed after the company name;
- "A; B; and C will compete for each order of the $X contract";
- "UPDATE: X has been added as an awardee…";
- "are sharing an estimated $X";
- a period typo between a division and its city;
- parentheticals inside a company name;
- unclosed parentheses;
- "St." inside a work-location list;
- a literal "999" bid count.
