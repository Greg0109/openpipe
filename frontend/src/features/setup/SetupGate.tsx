import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";
import { useSetupStatus } from "../../hooks/queries";
import { SetupWizard } from "./SetupWizard";

interface SetupControls {
  openWizard: () => void;
}
const SetupContext = createContext<SetupControls>({ openWizard: () => {} });
export const useSetupControls = () => useContext(SetupContext);

/**
 * Shows the wizard while `GET /api/setup/status` says setup is incomplete. "Skip for now" only hides it for this
 * page load (plain React state, so it reappears on reload). Settings / command palette can force it open again.
 */
export function SetupGate({ children }: { children: ReactNode }) {
  const status = useSetupStatus();
  const [dismissed, setDismissed] = useState(false);
  const [forced, setForced] = useState(false);
  const openWizard = useCallback(() => setForced(true), []);
  const controls = useMemo(() => ({ openWizard }), [openWizard]);
  const needs = status.data ? !status.data.completed : false;
  const show = forced || (needs && !dismissed);
  return (
    <SetupContext.Provider value={controls}>
      {children}
      {show && (
        <SetupWizard
          onDismiss={() => {
            setForced(false);
            setDismissed(true);
          }}
          onFinished={() => setForced(false)}
        />
      )}
    </SetupContext.Provider>
  );
}
