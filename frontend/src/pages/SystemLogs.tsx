// ==============================================================================
// File: src/pages/SystemLogs.tsx
// Description: Live System Logs & Observability Dashboard Page.
// Purpose: Embeds the real-time LiveLogViewer into the standard DashboardLayout,
//          enabling operators to inspect logs, filter by stream or severity,
//          and monitor background positioning and vision events.
// ==============================================================================

import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { LiveLogViewer } from '@/components/LiveLogViewer';

export default function SystemLogs() {
  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-foreground font-['Outfit']">
            System Logs & Telemetry
          </h1>
          <p className="text-muted-foreground text-sm mt-1">
            Real-time edge server streaming logs, positioning diagnostics, and computer vision audit records.
          </p>
        </div>

        <LiveLogViewer />
      </div>
    </DashboardLayout>
  );
}

