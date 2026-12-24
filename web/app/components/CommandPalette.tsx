import { commandOpen, drawer, openFill, tab } from "../store";

type Command = readonly [label: string, key: string, run: () => void];

const PAGES: Command[] = [
  ["Today", "1", () => (tab.value = "TODAY")],
  ["Markets", "2", () => (tab.value = "MARKETS")],
  ["Evidence", "3", () => (tab.value = "EVIDENCE")],
  ["Ledger", "4", () => (tab.value = "LEDGER")],
];

const TOOLS: Command[] = [
  ["Ops", "o", () => (drawer.value = "ops")],
  ["Journal", "g j", () => (drawer.value = "journal")],
  ["Log fill", "f", openFill],
];

function Group({ title, commands }: { title: string; commands: Command[] }) {
  return (
    <>
      <div class="group">{title}</div>
      <ul>
        {commands.map(([label, key, run]) => (
          <li
            key={label}
            onClick={() => {
              run();
              commandOpen.value = false;
            }}
          >
            <span>{label}</span>
            <kbd>{key}</kbd>
          </li>
        ))}
      </ul>
    </>
  );
}

export function CommandPalette() {
  if (!commandOpen.value) return null;
  return (
    <div class="cmd-backdrop" onClick={() => (commandOpen.value = false)}>
      <div class="cmd" onClick={(e) => e.stopPropagation()}>
        <h2>Command</h2>
        <Group title="PAGES" commands={PAGES} />
        <Group title="TOOLS" commands={TOOLS} />
      </div>
    </div>
  );
}
