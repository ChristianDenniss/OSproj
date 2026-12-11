export const NAV = [
    { to: "/", label: "Overview", end: true, blurb: "The numbers I glance at while talking" },
    { to: "/playbook", label: "Live demo", blurb: "My slide-free script for class (presentaion order)" },
    { to: "/architecture", label: "Architecture", blurb: "Process, threads, signals, shutdown" },
    { to: "/console", label: "Admin console", blurb: "Commands I type during the demo" },
    { to: "/activity", label: "Activity", blurb: "Live log: HTTP, access.log, server output" },
    { to: "/traffic", label: "Demo traffic", blurb: "Buttons that hit the real server" },
    { to: "/docroot", label: "Document root", blurb: "What each path is allowed to do" },
] as const;