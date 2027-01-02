# Asking the Project

With five agents, it's easy to know which one to run. With thirty, only the person who made them knows. **Ask** takes any message, finds the
agent or workflow that suits it, and runs that.

It goes in two steps. First to a **domain**, which is what belongs together, such as sales or support. Then to an agent or workflow in it.

![A message that went to support and then to refund, in words and on the diagram](../images/browser-ask.png)

## Make two domains

Start the page first, as in [Using a Project in Your Browser](browser.md). This example is a small shop.

**1. Make four agents.** For each, choose **New agent** and fill in its name and description. For **Instructions**, write "Answer in two
sentences."

| Name | Description |
|---|---|
| `quote` | Says what something costs |
| `refund` | Gives money back |
| `repair` | Mends what is broken |
| `answer` | Answers anything else |

Descriptions matter here. They are what a model reads to choose between agents.

**2. Make the first domain.** In the sidebar, open **Domains** and choose **New domain**.

- **Name:** `sales`
- **What is it for?** "Prices and orders"
- Under **What belongs to it**, tick `quote`.

Press **Review and save**, then **Save**.

**3. Make the second.** Choose **New domain** again.

- **Name:** `support`
- **What is it for?** "Payments, repairs and questions from customers"
- Tick `refund`, `repair` and `answer`.
- **If nothing fits:** `answer`

**4. Say who answers everything else.** Choose **Ask**, which is now at the top of the sidebar, and then **Set where messages go**. At **If nothing
fits**, choose `answer`, and save.

## See where a message goes

Write a message under **Ask**, and press **See where it goes**. This only chooses, so no agent runs and nothing is saved. Try these:

| Message | Where it should go |
|---|---|
| What does a lamp cost? | `sales`, then `quote` |
| I was charged twice | `support`, then `refund` |
| Do you like the sea? | Nothing fits, so `answer` |

The page shows each choice and why it was made, and the same path on the diagram. Press a box in the diagram to open what it stands for.

**Ask** chooses, and then runs what was chosen. The choices stay at the top of the run.

If the agent needs a value, such as a topic, the run ends and says which. Press **Fill these in** to ask again, with
your message already there and a field for each value. **See where it goes** shows the fields too.

## How it chooses

At each of the two steps, in this order:

1. **Rules,** if you wrote any. They look for words, and the first that fits wins.
2. **A model,** which reads the name and description of each place. It has to answer with one of them, or that none of them suits.
3. **If nothing fits,** the agent or workflow that you chose for that. If you chose nobody, the run ends and says that nothing here answers the message.

If a domain has only one thing in it, nobody is asked.

Asking a model costs a small extra call, so a message costs at most two. If the model can't be reached, the run fails and says so. It is never
sent somewhere by guessing.

"It said" is the reason that the model wrote. It helps you to improve a description, but it doesn't prove how the model decided.

## When a message goes to the wrong place

See which of the two choices was wrong, and change that one.

- **The wrong domain:** change what the domain is for, so that it says which messages belong there.
- **The wrong agent in the right domain:** change the description of that agent, or write **Instructions for the model** in the domain, such as
  "Anything about a late delivery goes to repair."
- **It should always go there:** add a rule.

To add a rule, press `support` in the diagram, and then **Edit**:

1. Press **Add a rule**.
2. **If the message contains:** `charged, refund`. Any one of them is enough.
3. **goes to:** `refund`

Press **See where it goes** to try it before you save. The reason is now "The message contains “charged”".

Words are found inside other words, so `help` also fits "helpful". A message such as "This is not about a refund" fits `refund` too. Use rules for
words that always mean the same, and leave the rest to the model.

Rules between domains work the same way. Press **Edit** under **Where messages go** on the **Ask** page.

## What a message can reach

**Anyone who can send a message can reach everything in your domains,** and whoever answers if nothing fits. What they write decides where it goes,
and someone can write a message so that it goes where they want.

- Keep an agent out of every domain if only some people should use it. It can still be run from its own page.
- Tools that [ask a person first](browser.md#approving-tools) still do.
- What runs can use everything that it can use when you run it yourself.

## Shared text in a domain

A domain can have shared text, such as how to speak to customers. Everything that runs because a message came through the domain gets it, including each
agent of a workflow. It comes before the agent's own.

An agent that you run from its own page doesn't get it. So an agent can be in two domains, and answer a little differently in each.

## Finding your way

**Group by domain** in the sidebar puts agents and workflows under their domains. One that is in several is listed in each, and the rest are under
**In no domain**. Your browser remembers it.

An agent's page says which domains it is in. Renaming it changes those domains and their rules too. Your
instructions stay as you wrote them. If they have the old name in them, you are told which to change.

## In the terminal

```bash
agentflow ask "I was charged twice"
agentflow ask --where "I was charged twice"
```

The second only chooses:

```
Went to support: "It is about a payment that went wrong."
Then to refund: The message contains “charged”
```

`agentflow ask` takes `--var` and `--project`, and ends with the same codes as [`agentflow run`](projects.md#running). With `--where`, it ends with 1 if the
message goes nowhere, or if a value is missing, and says which.

## From Python

```python
async with Project("my-project") as project:
    where = await project.where("I was charged twice")
    print(where.steps, where.to)

    run = await project.ask("I was charged twice")
    record = await run.wait()
    print(record.asked, record.answer)
```

`ask` takes `variables`, `approve` and `on_event`, as `start` does.

## The files

Each domain is a file, and so is where messages go. These are the ones from this guide.

`context/domains/sales.domain.md`:

```markdown
---
name: sales
description: Prices and orders
agents: [quote]
---
```

`context/domains/support.domain.md`:

```markdown
---
name: support
description: Payments, repairs and questions from customers
agents: [refund, repair, answer]
routingRules:
  - if: "'charged' in message or 'refund' in message"
    routeTo: refund
fallback: answer
---
```

`context/router.prompt.md`:

```markdown
---
name: router
fallback: answer
---
```

What is below the settings is the instructions for the model that chooses. `contextFiles` lists shared text, and `routerModel` names the model that chooses.
Without it, the project's own model is used. `llmFallback: false` in the router means that no model is asked between domains.

Python applications read the same files in another way. See [Domain Routing](domain-routing.md#what-projects-do-differently).
