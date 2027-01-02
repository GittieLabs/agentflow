# Connecting Web Services

An agent can only do what its [tools](../concepts/tools.md) let it do. In the page, you can make a tool that calls a web service, try it,
and give it to any agent, without writing code. Tools written in Python are in the same list.

If the service has an MCP server, [connect that](servers.md) instead. It describes its tools itself.

Start the page first, as in [Using a Project in Your Browser](browser.md).

![A tool's page, with its description, what it needs, what it calls and who uses it](../images/browser-tool.png)

## A service without a key

This finds where a place is, with [Open-Meteo](https://open-meteo.com/en/docs/geocoding-api).

1. Choose **New tool** in the sidebar, then **A web service**.
2. **What it's called:** `Find a place`. Agents then know it as `find_a_place`.
3. **What it does:** `Finds a city's country, population and time zone.` The model reads this to decide when to use the tool.
4. **Address:** paste `https://geocoding-api.open-meteo.com/v1/search?name={city}&count=1`.
   The form takes it apart: `city` becomes something the tool needs, and `count` is always sent.
5. Under **Try it**, write `Ghent` and press **Try it**. This really calls the service.
6. The page shows the whole answer. Press **Give back country**, **Give back population** and **Give back timezone**, so that the model
   reads those and not everything else. Press **Try it** again to see what it will read.
7. Press **Review and save**, then **Save**.
8. Open an agent, press **Edit**, tick **Find a place** under **Tools**, and save.

When you run that agent, it asks before it uses the tool. You see what it wants to send, and where.

## A service with a key

Most services give you a key. **Never write it in the form.** Put it in the project's `.env` file, with a name you choose:

```bash
WEATHER_API_KEY=the key they gave you
```

Then restart, as `.env` is read when AgentFlow starts. With Docker, press Ctrl-C and run `docker compose up`.

In the tool, press **Add a key**, and copy the rest from the service's documentation:

| Their documentation says | Goes | Its name there | Text before it |
|---|---|---|---|
| `X-Api-Key: YOUR_KEY` | as a header | `X-Api-Key` | |
| `Authorization: Bearer YOUR_KEY` | as a header | `Authorization` | `Bearer ` with a space after it |
| `?appid=YOUR_KEY` | after the ? | `appid` | |

If you paste an address with a key after the `?`, the form drops what looks like a key and asks for its variable's name. It can't recognise
every key, so look at **Always send** before you save.

The tool's page says whether the key is set. The key itself is never in the tool's file, on the page or in a run, and it is removed from
what the service answers before the model reads it. So a key needs at least 8 characters: hiding a shorter one would blank out ordinary
text.

## What it needs

These are the inputs that the model fills in each time. They have the same kinds as [named results](browser.md#what-an-agent-gives-back). Say
what each one is, such as "The town, in English". If the model gives something wrong, nothing is sent and the model is told why.

| Where it goes | When |
|---|---|
| In the address | You wrote its name there, as in `/v1/{city}/forecast` |
| After the `?` | Otherwise, with GET and DELETE |
| In the message sent | Otherwise, with POST, PUT and PATCH. You can choose after the `?` instead |

- If the service has another name for it, write that under **If the service calls it something else**. In a message, a dot puts one thing inside another:
  `filter.city`.
- Something that can be left out isn't sent when the model leaves it out.
- **Always send** is for what is the same each time, such as `units`.

## What it gives back

Long answers cost more and make it harder for a model to find what matters, so choose the parts it needs. In a list, choosing a part of one item gives back
that part of every item.

If a part that you chose isn't in an answer, the tool fails and says which, and the model is told. So choose only parts that are always there.

The model reads at most 20,000 characters of an answer.

## Asking before each use

A new tool asks a person before each use. Turn that off in the tool's form if it only looks something up. That is for every agent
that uses it. An agent can still ask for a tool that doesn't.

Keep it on for anything that sends, orders, changes or deletes something.

## Before you connect a service

- **A try is real.** If the tool places an order, trying it places an order. Tries aren't kept in past runs.
- **The model reads what the service answers,** and that text could try to mislead it. Be careful with services that return what strangers
  wrote, and keep approval on for an agent's other tools.
- **Anyone who can edit tools can send any key in `.env` to any address.** The review before saving says which key goes where. Read it, also when someone
  else's change arrives through Git.

## What isn't possible

| It is refused | Why |
|---|---|
| `{city}` in the service's own name, as in `https://{city}.example.com` | A model could then choose which service is called |
| An input of `.` or `..` in the address | It would change the address |
| A key over `http`, except to this computer or a private network | Others could read it on the way |
| Addresses such as `169.254.169.254` | Cloud servers hand out passwords there |
| Following a redirect | The key could go somewhere else. The tool tells you the new address |
| Answers over 1 MB, or that aren't text | |
| Answers that take over 30 seconds | You can raise it to 300, under **More** |

Nothing is tried again by itself, since that could place an order twice. Services that need you to sign in with an account, and computers that
can only reach the internet through a proxy, don't work yet.

## Services on your own computer

Use `http://localhost:8000`. In Docker, `localhost` is the container, so use `http://host.docker.internal:8000`. A service that only accepts
connections from `localhost` may have to be started with another setting, as the container isn't it.

## The file

Each tool is a file in `context/tools/`. Commit it, as you do agents.

```markdown
---
name: get_forecast
label: Weather forecast
method: GET
address: https://api.weather.example/v1/{city}/forecast
inputs:
  city:
    kind: text
    about: The town, in English
  days:
    kind: number
    optional: true
always:
  query:
    units: metric
keys:
  - variable: WEATHER_API_KEY
    header: X-Api-Key
take:
  temperature: current.temp_c
  summary: current.condition.text
approval: true
---
The forecast for a city, up to 7 days ahead.
```

| Setting | What it is |
|---|---|
| `name` | What agents list. The file's name if it's left out |
| `label` | What people see |
| `method` | `GET` (the default), `POST`, `PUT`, `PATCH` or `DELETE` |
| `address` | Where it is, without anything after a `?` |
| `inputs` | By name. Each has `kind`, and can have `about`, `choices`, `optional`, `each`, `to` (`query` or `body`) and `as`, its name at the service |
| `always` | `query`, `headers` and `body`, each with names and values |
| `keys` | A list. Each has `variable`, and either `header` or `query`. A header can have `before`, the text before the key |
| `take` | Names, and where each is in the answer. For a list, use `from` and `each`. One place on its own, such as `take: data.text`, gives back only that |
| `send` | `json` (the default) or `form`, for what is in the message |
| `approval` | `false` to not ask. If it's missing, it asks |
| `seconds` | The time limit. 30 if it's left out, and 300 at most |

```yaml
take:
  articles:
    from: data.results
    each:
      title: title
      link: url
```

`agentflow check` finds mistakes in these files without calling anything.

**Everyone who runs the project needs 0.23.0.** Earlier versions ignore these files, and refuse to run an agent that lists one of these tools.
