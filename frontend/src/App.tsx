import { Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from './components/shell/AppShell';
import { HistoryPage } from './features/dag/HistoryPage';
import { MemoryPage } from './features/memory/MemoryPage';
import { GovernancePage } from './features/pages/GovernancePage';
import { NotFoundPage } from './features/pages/NotFoundPage';
import { AuditPage, EvaluationPage, PrivacyPage } from './features/pages/OtherPages';

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/history" replace />} />
        <Route path="memory" element={<MemoryPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="governance" element={<GovernancePage />} />
        <Route path="privacy" element={<PrivacyPage />} />
        <Route path="evaluation" element={<EvaluationPage />} />
        <Route path="audit" element={<AuditPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
