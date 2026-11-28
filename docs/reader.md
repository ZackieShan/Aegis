# Reader

A page built on the [offline library](offline-library.md): **Reader** (`/read`)
opens anything in the library — an encyclopedia article, a field manual, a
book, a document you added — on Aegis's own page, in one quiet column. You can
highlight, write notes, keep your place, and hand what matters to Aegis's
memory so it is there in later conversations.

It works on a phone first, needs nothing from the internet, and keeps
everything per account.

| | | |
|---|---|---|
| ![The shelf: keep reading, kept, highlights, collections](media/reader-shelf.png) | ![An article with a highlight and the selection bar](media/reader-article.png) | ![A document page shown as printed above its text](media/reader-document.png) |

> **The Kitchen moved out.** Aegis used to have a kitchen of its own beside the
> Reader (`/kitchen`, the `manage_kitchen` tool, a "what can I make with…" job,
> *Cook from this* here). It was taken out when the household's cooking moved
> to the **Kitchen app** — a separate program with an index of the household's
> own cookbooks, a house cookbook, recipe cards read from photographs and a
> cook-along view. See [where the Kitchen went](#where-the-kitchen-went).

## Reader

### Getting to something

- **From a chat.** When Aegis cites the library, the link opens in the reader
  (in the full app, in a new tab so the chat stays where it is).
- **From the shelf** (`/read`): search the library, pick up what you were
  reading, or walk **the library, by shelf** — categories, then shelves, then
  the books and documents on each (cookbooks by style, history and literature
  by era, manuals by skill; see [the shelves](library-shelves.md)). A search
  shows books and documents *by that name* first, then the passages found in
  the texts; a search from inside a shelf stays in it. *By collection* is the
  plain list of collections; one made of documents lists them by title.
- **By link**: paste a library link into the search box.

### Reading

The **Aa** button sets text size, serif or sans, the paper (auto, light,
sepia, dark) and the column width; the choice is kept in that browser.

An **article** arrives as the library's HTML cut down to its text, tables,
pictures and links. Links to other pages of the same collection open in the
reader; links to the web are marked ↗ and open in a new tab.

A **document** (a PDF in a collection, or one you added) is shown page by
page as text, its lines joined back into paragraphs, so it reads comfortably
on a phone. **Show the page** puts the picture of the printed page above the
text — for figures, tables and anything where the layout matters — and *Show
each page as printed* in **Aa** does it for every page. Pages load as you
scroll; *More → Go to a page* jumps.

Your place is remembered (the page of a document, how far down an article).
The bookmark keeps something on the shelf under *Kept*.

Not everything can be shown: a collection's front page that is drawn by
script (the Gutenberg catalogue, the zimgit collections) says so and offers
the library's own viewer instead. Books and documents inside those
collections open normally — find them by searching, on their shelf, or under
the collection's documents. Your own PDFs and e-books (copied into the
library folder) open the same way; an e-book is shown page by page on a
fixed page size, so a place in it can be kept and linked.

### Highlights and notes

Select text and a bar appears: four colours, **Note**, **Remember**, and ⋯
(*Copy*). Tap a highlight to change its colour, add or edit
the note, give it to memory, or delete it. The highlighter button in the top
bar lists the highlights in what you are reading; *Highlights* on the shelf
lists all of them, and *Save as a file* exports them as Markdown.

A highlight is stored as a range of characters within the article (or within
one page of a document), together with the words themselves and a little of
what surrounds them. If the text has moved since — the library was updated —
the words are looked for again; if they are gone, the highlight stays in your
lists and says so.

### Giving a highlight to memory

**Remember** files the passage — with your note and where it came from — as a
note in one of your topics in [deep memory](memory-and-users.md): the topic
you name, or one called after what you were reading. From then on it is part
of what Aegis knows about that topic and can come up in later conversations.
It appears under *What Aegis knows about me* (`/mind`) like everything else,
marked *Highlighted while reading*, with a link straight back to the passage,
and can be edited or deleted there. Nothing is given to memory unless you
press Remember.

## Where the Kitchen went

Aegis keeps no recipes and has no tool that looks into the Kitchen app or
saves to it; the assistant is told so, and answers a cooking question from
what it knows while pointing at the app for anything to keep or cook from.
What is left in Aegis is a way there:

- the Kitchen is one of the apps in the [app drawer](drawer.md) (*Other apps*
  in the full app, a row of the menu on the family screen);
- `/kitchen` is a forwarding address to the drawer's app named *Kitchen* —
  `/kitchen?q=pound cake` arrives on that search — so old bookmarks, the
  `/kitchen [dish]` command and "open the kitchen" said in a chat still land
  there. A server that hosts no such app answers 404.

A photographed recipe is still *read* on the family screen (and its
ingredients can go on the shopping list); to keep it, photograph it in the
Kitchen app, which stores the picture beside the recipe.

## For administrators

- Everyone signed in may use the page; the library has to be switched on
  for the reader to open anything.
- Shelves and highlights are rows owned by an account (`reader_items`,
  `reader_marks`); deleting an account with its data removes them.
- A database from before the Kitchen moved out still has a `kitchen_recipes`
  table. Nothing reads or writes it any more — deleting an account does not
  clear it either, so drop it if it ever held anything
  (`DROP TABLE kitchen_recipes`).
- Page pictures of documents that live inside a collection need the PDF as a
  file; it is copied to `data/reader_cache/` the first time and dropped again
  when the folder passes 1.5 GB.

## What keeps it safe

Library pages are other people's HTML, shown on the same origin as the app,
so:

- an article is rebuilt from an allow-list of tags and attributes
  ([nh3](https://github.com/messense/nh3)): no script, no event handlers, no
  styles, no frames, forms or embedded objects. The page's
  Content-Security-Policy would refuse script anyway;
- pictures come through `/api/reference/asset`, which serves images only.
  SVG (formulas, diagrams) is served only to an `<img>`
  (`Sec-Fetch-Dest: image`), and every response from that path carries
  `default-src 'none'; sandbox`, set by the route and again by the middleware;
- a link only ever supplies a collection and a path inside it. The page is
  always fetched from the configured library server, whatever host the link
  names, and a path cannot climb out of its collection.

## API

```
GET    /api/reader/where                       which links are library links
GET    /api/reader/shelf                       kept, recent, latest highlights
GET    /api/reader/open?u=…|b=…&p=…[&page=N]   open something ({"problem", "original"} when it cannot be shown)
GET    /api/reader/items/{id}/pages?first=N    more pages of a document
GET    /api/reader/items/{id}/pages/{n}/image  a page as a picture (JPEG)
PATCH  /api/reader/items/{id}                  {"page" | "position" | "pinned"}
DELETE /api/reader/items/{id}                  off the shelf, with its highlights
GET    /api/reader/marks[?item=…]              highlights
GET    /api/reader/marks/export[?item=…]       … as Markdown
POST   /api/reader/items/{id}/marks            {"page","start","end","quote","prefix","suffix","note","color"}
PATCH  /api/reader/marks/{id}                  {"note","color"}
DELETE /api/reader/marks/{id}
POST   /api/reader/marks/{id}/remember         {"topic"} → a note in deep memory
GET    /api/reader/collections                 collections, with how many documents each holds
GET    /api/reader/collections/{id}/documents?q=&offset=
GET    /api/reader/shelves                     the tree: categories, shelves, how much is on each
GET    /api/reader/shelves/contents?shelf=&q=&offset=   what is on one shelf
GET    /api/reader/find?q=                     books and documents by title or author
```

## Code

| | |
|---|---|
| `services/reader/content.py` | library page → safe HTML; document pages → paragraphs; page pictures |
| `services/reader/shelf.py` | shelf, place, highlights, export, handing a highlight to memory |
| `services/reader/models.py` | the two tables |
| `routes/reader_routes.py` | the API |
| `static/lite/read.{js,css}` | the page |
| `static/js/readerLinks.js` | library links in a chat open in the reader |
| `routes/drawer_routes.py` (`/kitchen`), `services/drawer.py` (`address_of`) | the forwarding address to the Kitchen app |
| `tests/test_reader.py`, `tests/test_kitchen_moved_out.py` | |
