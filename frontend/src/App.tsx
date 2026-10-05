import { useEffect, useState } from "react";
import { type DummyItem, getDummy } from "./api";

export default function App() {
  const [item, setItem] = useState<DummyItem | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getDummy(1)
      .then(setItem)
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <main>
      <h1>OpenPipe</h1>
      <p>Run your Github/Gitlab CI/CD Pipelines locally with ease!</p>
      {error && <p role="alert">Backend unreachable: {error}</p>}
      {item && <p data-testid="message">{item.message}</p>}
    </main>
  );
}
