import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { DashboardProvider } from "@/context/DashboardContext";
import AppShell from "@/layout/AppShell";
import OverviewPage from "@/pages/OverviewPage";
import PlaybookPage from "@/pages/PlaybookPage";
import ArchitecturePage from "@/pages/ArchitecturePage";
import ConsolePage from "@/pages/ConsolePage";
import ActivityPage from "@/pages/ActivityPage";
import TrafficPage from "@/pages/TrafficPage";
import DocRootPage from "@/pages/DocRootPage";

export default function App() {
    return (
        <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
            <DashboardProvider>
                <Routes>
                    <Route element={<AppShell />}>
                        <Route index element={<OverviewPage />} />
                        <Route path="playbook" element={<PlaybookPage />} />
                        <Route path="architecture" element={<ArchitecturePage />} />
                        <Route path="console" element={<ConsolePage />} />
                        <Route path="activity" element={<ActivityPage />} />
                        <Route path="traffic" element={<TrafficPage />} />
                        <Route path="docroot" element={<DocRootPage />} />
                        <Route path="*" element={<Navigate to="/" replace />} />
                    </Route>
                </Routes>
            </DashboardProvider>
        </BrowserRouter>
    );
}