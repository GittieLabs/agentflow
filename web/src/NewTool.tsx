/** The kinds of tools that can be made here. */
export function NewTool() {
  return (
    <section>
      <h2>New tool</h2>
      <ul className="kinds" aria-label="Kinds of tools">
        <li>
          <a href="#/new/tool/web">A web service</a>
          <p>One request to an address, such as for a weather forecast. You describe what it needs, from its documentation.</p>
        </li>
        <li>
          <a href="#/new/server">An MCP server</a>
          <p>A server that says which tools it has and what each needs. You choose the ones that agents can use.</p>
        </li>
      </ul>
    </section>
  );
}
