/**
 * Code-Coder WebUI - Internationalization (i18n)
 * Supports: EN (English), DE (Deutsch), FR (Français)
 */
const I18n = {
    locale: localStorage.getItem('cc-locale') || 'en',

    translations: {
        en: {
            app: {
                title: 'Code-Coder WebUI',
            },
            nav: {
                dashboard: 'Dashboard', projects: 'Projects', workspace: 'Workspace',
                git: 'Git', orchestrator: 'Orchestrator', agents: 'Agents',
                roles: 'Roles', bossChat: 'Boss Chat', updates: 'Updates', settings: 'Settings',
            },
            common: {
                loading: 'Loading...', refresh: 'Refresh', save: 'Save', cancel: 'Cancel',
                close: 'Close', delete: 'Delete', edit: 'Edit', add: 'Add',
                search: 'Search', confirm: 'Confirm', connected: 'Connected',
                disconnected: 'Disconnected', none: 'None', noActivity: 'No recent activity',
            },
            dashboard: {
                title: 'Dashboard', subtitle: 'Overview of your coding environment',
                tabs: { overview: 'Overview', metrics: 'Metrics', system: 'System', logs: 'Logs' },
                stats: {
                    projects: 'Projects', activeProjects: 'Active Projects',
                    agents: 'Agents', runningAgents: 'Running Agents',
                    tasks: 'Tasks', pendingTasks: 'Pending Tasks',
                    git: 'Git', uncommittedChanges: 'Uncommitted Changes',
                },
                cards: {
                    activeProject: 'Active Project', agentStatus: 'Agent Status',
                    systemStats: 'System Stats', recentActivity: 'Recent Activity',
                    systemInfo: 'System Information', configuration: 'Configuration',
                    systemLogs: 'System Logs', metrics: 'Metrics',
                },
                loading: {
                    project: 'Loading project information...',
                    agents: 'Loading agent status...', stats: 'Loading system stats...',
                    metrics: 'Loading metrics...', sysinfo: 'Loading system info...',
                    config: 'Loading configuration...', logs: 'Loading logs...',
                },
            },
            projects: {
                title: 'Projects', subtitle: 'Manage your coding projects',
                searchPlaceholder: 'Search projects...', addProject: 'Add Project',
                noActiveProject: 'No active project', loading: 'Loading projects...',
                cloneRepo: 'Clone Repository',
            },
            workspace: {
                title: 'Workspace', subtitle: 'File browser and editor',
                newFile: 'New File', newFolder: 'New Folder', upload: 'Upload',
                refresh: 'Refresh', selectFile: 'Select a file to view or edit',
            },
            git: {
                title: 'Git', subtitle: 'Version control management',
                currentBranch: 'Current Branch', ahead: 'Ahead', behind: 'Behind',
                newBranch: 'New Branch', pull: 'Pull', push: 'Push',
                recentCommits: 'Recent Commits', loadMore: 'Load More',
                unstagedChanges: 'Unstaged Changes', stagedChanges: 'Staged Changes',
                stageAll: 'Stage All', unstageAll: 'Unstage All',
                commitChanges: 'Commit Changes', noStagedChanges: 'No staged changes',
                loadingStatus: 'Loading git status...',
            },
            orchestrator: {
                title: 'Orchestrator', subtitle: 'Agent orchestration and workflow management',
                project: 'Project:', status: 'Status:', noProjectSelected: 'No project selected',
                idle: 'Idle', running: 'Running', paused: 'Paused', error: 'Error',
                start: 'Start', pause: 'Pause', resume: 'Resume', stop: 'Stop',
                liveLogs: 'Live Logs', autoScroll: 'Auto-scroll', clearLogs: 'Clear Logs',
                startRunToSeeLogs: 'Start a run to see logs here', runHistory: 'Run History',
            },
            agents: {
                title: 'Agents', subtitle: 'Configure and manage AI agents',
                searchPlaceholder: 'Search agents...', addAgent: 'Add Agent',
                allAgents: 'All Agents', configured: 'Configured', available: 'Available',
                ready: 'Ready', notConfigured: 'Not Configured', loading: 'Loading agents...',
                agentDetails: 'Agent Details', selectAgent: 'Select an agent to view details',
                noAgentsFound: 'No Agents Found', noAgentsMatch: 'No agents match your criteria',
                clearFilter: 'Clear Filter', testConnection: 'Test Connection',
            },
            roles: {
                title: 'Roles', subtitle: 'Assign agents to workflow roles',
                compatibilityHint: 'Each role requires specific agent capabilities. Only compatible agents are shown.',
                validateConfig: 'Validate Configuration', loading: 'Loading roles...',
                noRolesDefined: 'No Roles Defined',
            },
            bossChat: {
                title: 'Boss Chat', subtitle: 'Chat with the AI orchestrator',
                clearChat: 'Clear Chat', noProjectSelected: 'No project selected',
                inputPlaceholder: 'Type your message... (Enter to send, Shift+Enter for new line)',
                send: 'Send',
                greeting: "Hello! I'm the Boss Agent. I can help you manage your project and coordinate agents. How can I help you today?",
            },
            updates: {
                title: 'Updates', subtitle: 'Check and install updates for Code-Coder and agents',
                tabs: { codeCoder: 'Code-Coder', agents: 'Agents', webui: 'WebUI' },
                codeCoder: {
                    updateCard: 'Code-Coder Update', infoCard: 'Update Information',
                    repoAutoDetected: 'Repository location is auto-detected',
                    changesPreserved: 'Local changes will be preserved (stashed)',
                    restoreStash: 'You can restore stashed changes after update',
                    checkingForUpdates: 'Checking for updates...',
                },
                agents: {
                    installationStatus: 'Agent Installation Status',
                    refresh: 'Refresh', installAllMissing: 'Install All Missing',
                    checking: 'Checking agents...',
                },
                webui: {
                    statusCard: 'WebUI Status', infoCard: 'WebUI Information',
                    bundled: 'The WebUI is bundled with Code-Coder',
                    withUpdates: 'Updates are installed with Code-Coder updates',
                    runWith: 'Run with: coder webui', checkingStatus: 'Checking WebUI status...',
                },
            },
            settings: {
                title: 'Settings', subtitle: 'Configure your Code-Coder environment',
                nav: {
                    general: 'General', appearance: 'Appearance', language: 'Language',
                    api: 'API Configuration', agentSettings: 'Agent Settings', controlCenter: 'Control Center',
                },
                controlCenter: {
                    title: 'Control Center',
                    subtitle: 'Configure provider, subscription and role assignment for this host.',
                },
                general: {
                    title: 'General Settings', defaultProject: 'Default Project',
                    autoSave: 'Auto-save', autoSaveHint: 'Automatically save file changes',
                    autoRefresh: 'Auto-refresh Dashboard', refreshInterval: 'Refresh Interval (s)',
                    notifications: 'Desktop Notifications',
                },
                appearance: {
                    title: 'Appearance', theme: 'Theme',
                    dark: 'Dark', light: 'Light', auto: 'System Default',
                    sidebarCollapsed: 'Collapsed sidebar by default',
                    compactMode: 'Compact mode', animationsEnabled: 'Enable animations',
                },
                language: {
                    title: 'Language', selectLanguage: 'Select Interface Language',
                    en: 'English', de: 'Deutsch', fr: 'Français',
                    hint: 'Changes apply immediately and are saved for future sessions.',
                },
                api: {
                    title: 'API Configuration', baseUrl: 'API Base URL',
                    timeout: 'Request Timeout (ms)', timeoutHint: 'Maximum time to wait for API responses',
                },
                agentSettings: {
                    title: 'Agent Settings', maxConcurrent: 'Max Concurrent Agents',
                    agentTimeout: 'Agent Timeout (s)', retryOnError: 'Retry on error',
                    retryHint: 'Automatically retry failed agent requests',
                },
                saveSettings: 'Save Settings', settingsSaved: 'Settings saved successfully',
            },
            modals: {
                addProject: {
                    title: 'Add New Project', nameLabel: 'Project Name *',
                    namePlaceholder: 'Enter project name...',
                    pathLabel: 'Project Path *', pathPlaceholder: '/path/to/project',
                    descLabel: 'Description (optional)', descPlaceholder: 'Brief project description...',
                    confirm: 'Add Project',
                },
                cloneProject: {
                    title: 'Clone Repository', urlLabel: 'Repository URL *',
                    urlPlaceholder: 'https://github.com/user/repo.git',
                    nameLabel: 'Project Name', namePlaceholder: 'Auto-detected from URL',
                    confirm: 'Clone',
                },
                deleteProject: {
                    title: 'Delete Project', message: 'Are you sure you want to delete',
                    warning: 'This action cannot be undone.', confirm: 'Delete',
                },
                commit: {
                    title: 'Create Commit', messageLabel: 'Commit Message *',
                    messagePlaceholder: 'Enter a descriptive commit message...',
                    hint: "Describe the changes you're committing", confirm: 'Commit',
                },
                branch: {
                    title: 'Create Branch', nameLabel: 'Branch Name *',
                    namePlaceholder: 'feature/new-feature',
                    hint: 'Use lowercase letters, numbers, and hyphens',
                    checkout: 'Checkout new branch', confirm: 'Create Branch',
                },
                agent: { title: 'Configure Agent', save: 'Save Agent' },
                agentTest: { title: 'Test Agent Connection' },
                installUpdate: { title: 'Install Update', confirm: 'Install Update' },
                keyboard: {
                    title: 'Keyboard Shortcuts',
                    nav: 'Navigation', actions: 'Actions', git: 'Git', chat: 'Chat',
                },
                confirmAction: { title: 'Confirm Action', message: 'Are you sure you want to proceed?' },
            },
            notifications: {
                welcome: 'Welcome', welcomeMsg: 'Code-Coder WebUI is ready! Start by creating a new project.',
                systemReady: 'System Ready', systemReadyMsg: 'All systems operational. Connected to backend.',
                noNotifications: 'No notifications', allCaughtUp: "You're all caught up!",
            },
        },

        de: {
            app: {
                title: 'Code-Coder WebUI',
            },
            nav: {
                dashboard: 'Dashboard', projects: 'Projekte', workspace: 'Arbeitsbereich',
                git: 'Git', orchestrator: 'Orchestrator', agents: 'Agenten',
                roles: 'Rollen', bossChat: 'Boss Chat', updates: 'Updates', settings: 'Einstellungen',
            },
            common: {
                loading: 'Laden...', refresh: 'Aktualisieren', save: 'Speichern', cancel: 'Abbrechen',
                close: 'Schließen', delete: 'Löschen', edit: 'Bearbeiten', add: 'Hinzufügen',
                search: 'Suchen', confirm: 'Bestätigen', connected: 'Verbunden',
                disconnected: 'Getrennt', none: 'Keine', noActivity: 'Keine aktuellen Aktivitäten',
            },
            dashboard: {
                title: 'Dashboard', subtitle: 'Übersicht Ihrer Coding-Umgebung',
                tabs: { overview: 'Übersicht', metrics: 'Metriken', system: 'System', logs: 'Protokolle' },
                stats: {
                    projects: 'Projekte', activeProjects: 'Aktive Projekte',
                    agents: 'Agenten', runningAgents: 'Laufende Agenten',
                    tasks: 'Aufgaben', pendingTasks: 'Offene Aufgaben',
                    git: 'Git', uncommittedChanges: 'Uncommittete Änderungen',
                },
                cards: {
                    activeProject: 'Aktives Projekt', agentStatus: 'Agenten-Status',
                    systemStats: 'System-Statistiken', recentActivity: 'Letzte Aktivitäten',
                    systemInfo: 'Systeminformationen', configuration: 'Konfiguration',
                    systemLogs: 'Systemprotokolle', metrics: 'Metriken',
                },
                loading: {
                    project: 'Projektinformationen werden geladen...',
                    agents: 'Agenten-Status wird geladen...', stats: 'Systemstatistiken werden geladen...',
                    metrics: 'Metriken werden geladen...', sysinfo: 'Systeminfo wird geladen...',
                    config: 'Konfiguration wird geladen...', logs: 'Protokolle werden geladen...',
                },
            },
            projects: {
                title: 'Projekte', subtitle: 'Verwalten Sie Ihre Coding-Projekte',
                searchPlaceholder: 'Projekte suchen...', addProject: 'Projekt hinzufügen',
                noActiveProject: 'Kein aktives Projekt', loading: 'Projekte werden geladen...',
                cloneRepo: 'Repository klonen',
            },
            workspace: {
                title: 'Arbeitsbereich', subtitle: 'Datei-Browser und Editor',
                newFile: 'Neue Datei', newFolder: 'Neuer Ordner', upload: 'Hochladen',
                refresh: 'Aktualisieren', selectFile: 'Datei zum Anzeigen oder Bearbeiten auswählen',
            },
            git: {
                title: 'Git', subtitle: 'Versionskontrolle',
                currentBranch: 'Aktueller Branch', ahead: 'Voraus', behind: 'Zurück',
                newBranch: 'Neuer Branch', pull: 'Pull', push: 'Push',
                recentCommits: 'Letzte Commits', loadMore: 'Mehr laden',
                unstagedChanges: 'Nicht gestaged Änderungen', stagedChanges: 'Gestagede Änderungen',
                stageAll: 'Alle stagen', unstageAll: 'Alle entstagen',
                commitChanges: 'Änderungen committen', noStagedChanges: 'Keine gestageden Änderungen',
                loadingStatus: 'Git-Status wird geladen...',
            },
            orchestrator: {
                title: 'Orchestrator', subtitle: 'Agenten-Orchestrierung und Workflow-Management',
                project: 'Projekt:', status: 'Status:', noProjectSelected: 'Kein Projekt ausgewählt',
                idle: 'Inaktiv', running: 'Läuft', paused: 'Pausiert', error: 'Fehler',
                start: 'Starten', pause: 'Pausieren', resume: 'Fortsetzen', stop: 'Stoppen',
                liveLogs: 'Live-Protokolle', autoScroll: 'Auto-Scroll', clearLogs: 'Protokolle löschen',
                startRunToSeeLogs: 'Starten Sie einen Lauf, um Protokolle zu sehen', runHistory: 'Lauf-Verlauf',
            },
            agents: {
                title: 'Agenten', subtitle: 'KI-Agenten konfigurieren und verwalten',
                searchPlaceholder: 'Agenten suchen...', addAgent: 'Agent hinzufügen',
                allAgents: 'Alle Agenten', configured: 'Konfiguriert', available: 'Verfügbar',
                ready: 'Bereit', notConfigured: 'Nicht konfiguriert', loading: 'Agenten werden geladen...',
                agentDetails: 'Agenten-Details', selectAgent: 'Agent auswählen, um Details anzuzeigen',
                noAgentsFound: 'Keine Agenten gefunden', noAgentsMatch: 'Keine Agenten entsprechen den Kriterien',
                clearFilter: 'Filter löschen', testConnection: 'Verbindung testen',
            },
            roles: {
                title: 'Rollen', subtitle: 'Agenten Workflow-Rollen zuweisen',
                compatibilityHint: 'Jede Rolle erfordert spezifische Agenten-Fähigkeiten. Nur kompatible Agenten werden angezeigt.',
                validateConfig: 'Konfiguration prüfen', loading: 'Rollen werden geladen...',
                noRolesDefined: 'Keine Rollen definiert',
            },
            bossChat: {
                title: 'Boss Chat', subtitle: 'Chat mit dem KI-Orchestrator',
                clearChat: 'Chat löschen', noProjectSelected: 'Kein Projekt ausgewählt',
                inputPlaceholder: 'Nachricht eingeben... (Enter zum Senden, Shift+Enter für neue Zeile)',
                send: 'Senden',
                greeting: 'Hallo! Ich bin der Boss-Agent. Ich kann Ihnen helfen, Ihr Projekt zu verwalten und Agenten zu koordinieren. Wie kann ich Ihnen heute helfen?',
            },
            updates: {
                title: 'Updates', subtitle: 'Updates für Code-Coder und Agenten prüfen und installieren',
                tabs: { codeCoder: 'Code-Coder', agents: 'Agenten', webui: 'WebUI' },
                codeCoder: {
                    updateCard: 'Code-Coder Update', infoCard: 'Update-Informationen',
                    repoAutoDetected: 'Repository-Standort wird automatisch erkannt',
                    changesPreserved: 'Lokale Änderungen werden beibehalten (gestashed)',
                    restoreStash: 'Sie können gestashede Änderungen nach dem Update wiederherstellen',
                    checkingForUpdates: 'Nach Updates suchen...',
                },
                agents: {
                    installationStatus: 'Agenten-Installationsstatus',
                    refresh: 'Aktualisieren', installAllMissing: 'Alle fehlenden installieren',
                    checking: 'Agenten werden überprüft...',
                },
                webui: {
                    statusCard: 'WebUI-Status', infoCard: 'WebUI-Informationen',
                    bundled: 'Das WebUI ist im Code-Coder enthalten',
                    withUpdates: 'Updates werden mit Code-Coder-Updates installiert',
                    runWith: 'Starten mit: coder webui', checkingStatus: 'WebUI-Status wird überprüft...',
                },
            },
            settings: {
                title: 'Einstellungen', subtitle: 'Code-Coder-Umgebung konfigurieren',
                nav: {
                    general: 'Allgemein', appearance: 'Erscheinungsbild', language: 'Sprache',
                    api: 'API-Konfiguration', agentSettings: 'Agenten-Einstellungen', controlCenter: 'Control Center',
                },
                controlCenter: {
                    title: 'Control Center',
                    subtitle: 'Konfiguriere Provider, Subscription und Rollenzuweisung für diesen Host.',
                },
                general: {
                    title: 'Allgemeine Einstellungen', defaultProject: 'Standardprojekt',
                    autoSave: 'Automatisch speichern', autoSaveHint: 'Dateiänderungen automatisch speichern',
                    autoRefresh: 'Dashboard automatisch aktualisieren', refreshInterval: 'Aktualisierungsintervall (s)',
                    notifications: 'Desktop-Benachrichtigungen',
                },
                appearance: {
                    title: 'Erscheinungsbild', theme: 'Design',
                    dark: 'Dunkel', light: 'Hell', auto: 'Systemstandard',
                    sidebarCollapsed: 'Seitenleiste standardmäßig eingeklappt',
                    compactMode: 'Kompakter Modus', animationsEnabled: 'Animationen aktivieren',
                },
                language: {
                    title: 'Sprache', selectLanguage: 'Oberflächensprache auswählen',
                    en: 'English', de: 'Deutsch', fr: 'Français',
                    hint: 'Änderungen werden sofort übernommen und für zukünftige Sitzungen gespeichert.',
                },
                api: {
                    title: 'API-Konfiguration', baseUrl: 'API-Basis-URL',
                    timeout: 'Anfrage-Timeout (ms)', timeoutHint: 'Maximale Wartezeit für API-Antworten',
                },
                agentSettings: {
                    title: 'Agenten-Einstellungen', maxConcurrent: 'Maximale gleichzeitige Agenten',
                    agentTimeout: 'Agenten-Timeout (s)', retryOnError: 'Bei Fehler wiederholen',
                    retryHint: 'Fehlgeschlagene Agenten-Anfragen automatisch wiederholen',
                },
                saveSettings: 'Einstellungen speichern', settingsSaved: 'Einstellungen erfolgreich gespeichert',
            },
            modals: {
                addProject: {
                    title: 'Neues Projekt hinzufügen', nameLabel: 'Projektname *',
                    namePlaceholder: 'Projektnamen eingeben...',
                    pathLabel: 'Projektpfad *', pathPlaceholder: '/pfad/zum/projekt',
                    descLabel: 'Beschreibung (optional)', descPlaceholder: 'Kurze Projektbeschreibung...',
                    confirm: 'Projekt hinzufügen',
                },
                cloneProject: {
                    title: 'Repository klonen', urlLabel: 'Repository-URL *',
                    urlPlaceholder: 'https://github.com/benutzer/repo.git',
                    nameLabel: 'Projektname', namePlaceholder: 'Automatisch aus URL erkannt',
                    confirm: 'Klonen',
                },
                deleteProject: {
                    title: 'Projekt löschen', message: 'Möchten Sie wirklich löschen',
                    warning: 'Diese Aktion kann nicht rückgängig gemacht werden.', confirm: 'Löschen',
                },
                commit: {
                    title: 'Commit erstellen', messageLabel: 'Commit-Nachricht *',
                    messagePlaceholder: 'Beschreibende Commit-Nachricht eingeben...',
                    hint: 'Beschreiben Sie die Änderungen, die Sie committen', confirm: 'Committen',
                },
                branch: {
                    title: 'Branch erstellen', nameLabel: 'Branch-Name *',
                    namePlaceholder: 'feature/neue-funktion',
                    hint: 'Kleinbuchstaben, Zahlen und Bindestriche verwenden',
                    checkout: 'Neuen Branch auschecken', confirm: 'Branch erstellen',
                },
                agent: { title: 'Agent konfigurieren', save: 'Agent speichern' },
                agentTest: { title: 'Agenten-Verbindung testen' },
                installUpdate: { title: 'Update installieren', confirm: 'Update installieren' },
                keyboard: {
                    title: 'Tastaturkürzel',
                    nav: 'Navigation', actions: 'Aktionen', git: 'Git', chat: 'Chat',
                },
                confirmAction: { title: 'Aktion bestätigen', message: 'Möchten Sie wirklich fortfahren?' },
            },
            notifications: {
                welcome: 'Willkommen', welcomeMsg: 'Code-Coder WebUI ist bereit! Erstellen Sie zunächst ein neues Projekt.',
                systemReady: 'System bereit', systemReadyMsg: 'Alle Systeme betriebsbereit. Mit Backend verbunden.',
                noNotifications: 'Keine Benachrichtigungen', allCaughtUp: 'Alles auf dem neuesten Stand!',
            },
        },

        fr: {
            app: {
                title: 'Code-Coder WebUI',
            },
            nav: {
                dashboard: 'Tableau de bord', projects: 'Projets', workspace: 'Espace de travail',
                git: 'Git', orchestrator: 'Orchestrateur', agents: 'Agents',
                roles: 'Rôles', bossChat: 'Boss Chat', updates: 'Mises à jour', settings: 'Paramètres',
            },
            common: {
                loading: 'Chargement...', refresh: 'Actualiser', save: 'Enregistrer', cancel: 'Annuler',
                close: 'Fermer', delete: 'Supprimer', edit: 'Modifier', add: 'Ajouter',
                search: 'Rechercher', confirm: 'Confirmer', connected: 'Connecté',
                disconnected: 'Déconnecté', none: 'Aucun', noActivity: 'Aucune activité récente',
            },
            dashboard: {
                title: 'Tableau de bord', subtitle: 'Vue d\'ensemble de votre environnement de développement',
                tabs: { overview: 'Aperçu', metrics: 'Métriques', system: 'Système', logs: 'Journaux' },
                stats: {
                    projects: 'Projets', activeProjects: 'Projets actifs',
                    agents: 'Agents', runningAgents: 'Agents actifs',
                    tasks: 'Tâches', pendingTasks: 'Tâches en attente',
                    git: 'Git', uncommittedChanges: 'Modifications non commitées',
                },
                cards: {
                    activeProject: 'Projet actif', agentStatus: 'Statut des agents',
                    systemStats: 'Statistiques système', recentActivity: 'Activité récente',
                    systemInfo: 'Informations système', configuration: 'Configuration',
                    systemLogs: 'Journaux système', metrics: 'Métriques',
                },
                loading: {
                    project: 'Chargement des informations du projet...',
                    agents: 'Chargement du statut des agents...', stats: 'Chargement des statistiques...',
                    metrics: 'Chargement des métriques...', sysinfo: 'Chargement des infos système...',
                    config: 'Chargement de la configuration...', logs: 'Chargement des journaux...',
                },
            },
            projects: {
                title: 'Projets', subtitle: 'Gérer vos projets de développement',
                searchPlaceholder: 'Rechercher des projets...', addProject: 'Ajouter un projet',
                noActiveProject: 'Aucun projet actif', loading: 'Chargement des projets...',
                cloneRepo: 'Cloner un dépôt',
            },
            workspace: {
                title: 'Espace de travail', subtitle: 'Navigateur de fichiers et éditeur',
                newFile: 'Nouveau fichier', newFolder: 'Nouveau dossier', upload: 'Téléverser',
                refresh: 'Actualiser', selectFile: 'Sélectionnez un fichier pour l\'afficher ou le modifier',
            },
            git: {
                title: 'Git', subtitle: 'Gestion de versions',
                currentBranch: 'Branche actuelle', ahead: 'En avance', behind: 'En retard',
                newBranch: 'Nouvelle branche', pull: 'Tirer', push: 'Pousser',
                recentCommits: 'Commits récents', loadMore: 'Charger plus',
                unstagedChanges: 'Modifications non indexées', stagedChanges: 'Modifications indexées',
                stageAll: 'Tout indexer', unstageAll: 'Tout désindexer',
                commitChanges: 'Commiter les modifications', noStagedChanges: 'Aucune modification indexée',
                loadingStatus: 'Chargement du statut Git...',
            },
            orchestrator: {
                title: 'Orchestrateur', subtitle: 'Orchestration des agents et gestion des workflows',
                project: 'Projet:', status: 'Statut:', noProjectSelected: 'Aucun projet sélectionné',
                idle: 'Inactif', running: 'En cours', paused: 'En pause', error: 'Erreur',
                start: 'Démarrer', pause: 'Mettre en pause', resume: 'Reprendre', stop: 'Arrêter',
                liveLogs: 'Journaux en direct', autoScroll: 'Défilement auto', clearLogs: 'Effacer les journaux',
                startRunToSeeLogs: 'Démarrez une exécution pour voir les journaux', runHistory: 'Historique',
            },
            agents: {
                title: 'Agents', subtitle: 'Configurer et gérer les agents IA',
                searchPlaceholder: 'Rechercher des agents...', addAgent: 'Ajouter un agent',
                allAgents: 'Tous les agents', configured: 'Configurés', available: 'Disponibles',
                ready: 'Prêts', notConfigured: 'Non configurés', loading: 'Chargement des agents...',
                agentDetails: 'Détails de l\'agent', selectAgent: 'Sélectionnez un agent pour voir ses détails',
                noAgentsFound: 'Aucun agent trouvé', noAgentsMatch: 'Aucun agent ne correspond aux critères',
                clearFilter: 'Effacer le filtre', testConnection: 'Tester la connexion',
            },
            roles: {
                title: 'Rôles', subtitle: 'Assigner des agents aux rôles de workflow',
                compatibilityHint: 'Chaque rôle nécessite des capacités spécifiques. Seuls les agents compatibles sont affichés.',
                validateConfig: 'Valider la configuration', loading: 'Chargement des rôles...',
                noRolesDefined: 'Aucun rôle défini',
            },
            bossChat: {
                title: 'Boss Chat', subtitle: 'Discuter avec l\'orchestrateur IA',
                clearChat: 'Effacer le chat', noProjectSelected: 'Aucun projet sélectionné',
                inputPlaceholder: 'Tapez votre message... (Entrée pour envoyer, Shift+Entrée pour nouvelle ligne)',
                send: 'Envoyer',
                greeting: 'Bonjour! Je suis l\'Agent Boss. Je peux vous aider à gérer votre projet et coordonner les agents. Comment puis-je vous aider aujourd\'hui?',
            },
            updates: {
                title: 'Mises à jour', subtitle: 'Vérifier et installer les mises à jour pour Code-Coder et les agents',
                tabs: { codeCoder: 'Code-Coder', agents: 'Agents', webui: 'WebUI' },
                codeCoder: {
                    updateCard: 'Mise à jour Code-Coder', infoCard: 'Informations de mise à jour',
                    repoAutoDetected: 'Emplacement du dépôt détecté automatiquement',
                    changesPreserved: 'Les modifications locales seront préservées (stashées)',
                    restoreStash: 'Vous pouvez restaurer les modifications stashées après la mise à jour',
                    checkingForUpdates: 'Recherche de mises à jour...',
                },
                agents: {
                    installationStatus: 'Statut d\'installation des agents',
                    refresh: 'Actualiser', installAllMissing: 'Installer tous les manquants',
                    checking: 'Vérification des agents...',
                },
                webui: {
                    statusCard: 'Statut WebUI', infoCard: 'Informations WebUI',
                    bundled: 'Le WebUI est intégré avec Code-Coder',
                    withUpdates: 'Les mises à jour sont installées avec les mises à jour Code-Coder',
                    runWith: 'Lancer avec: coder webui', checkingStatus: 'Vérification du statut WebUI...',
                },
            },
            settings: {
                title: 'Paramètres', subtitle: 'Configurer votre environnement Code-Coder',
                nav: {
                    general: 'Général', appearance: 'Apparence', language: 'Langue',
                    api: 'Configuration API', agentSettings: 'Paramètres des agents', controlCenter: 'Control Center',
                },
                controlCenter: {
                    title: 'Control Center',
                    subtitle: 'Configurer le fournisseur, l\'abonnement et l\'attribution de rôles pour cet hôte.',
                },
                general: {
                    title: 'Paramètres généraux', defaultProject: 'Projet par défaut',
                    autoSave: 'Sauvegarde automatique', autoSaveHint: 'Sauvegarder automatiquement les modifications de fichiers',
                    autoRefresh: 'Actualisation automatique du tableau de bord', refreshInterval: 'Intervalle d\'actualisation (s)',
                    notifications: 'Notifications bureau',
                },
                appearance: {
                    title: 'Apparence', theme: 'Thème',
                    dark: 'Sombre', light: 'Clair', auto: 'Par défaut du système',
                    sidebarCollapsed: 'Barre latérale réduite par défaut',
                    compactMode: 'Mode compact', animationsEnabled: 'Activer les animations',
                },
                language: {
                    title: 'Langue', selectLanguage: 'Sélectionner la langue de l\'interface',
                    en: 'English', de: 'Deutsch', fr: 'Français',
                    hint: 'Les modifications s\'appliquent immédiatement et sont sauvegardées pour les sessions futures.',
                },
                api: {
                    title: 'Configuration API', baseUrl: 'URL de base API',
                    timeout: 'Délai d\'attente (ms)', timeoutHint: 'Temps d\'attente maximum pour les réponses API',
                },
                agentSettings: {
                    title: 'Paramètres des agents', maxConcurrent: 'Agents simultanés maximum',
                    agentTimeout: 'Délai d\'attente agent (s)', retryOnError: 'Réessayer en cas d\'erreur',
                    retryHint: 'Réessayer automatiquement les requêtes d\'agent échouées',
                },
                saveSettings: 'Enregistrer les paramètres', settingsSaved: 'Paramètres enregistrés avec succès',
            },
            modals: {
                addProject: {
                    title: 'Ajouter un nouveau projet', nameLabel: 'Nom du projet *',
                    namePlaceholder: 'Entrez le nom du projet...',
                    pathLabel: 'Chemin du projet *', pathPlaceholder: '/chemin/vers/projet',
                    descLabel: 'Description (optionnelle)', descPlaceholder: 'Courte description du projet...',
                    confirm: 'Ajouter le projet',
                },
                cloneProject: {
                    title: 'Cloner le dépôt', urlLabel: 'URL du dépôt *',
                    urlPlaceholder: 'https://github.com/utilisateur/repo.git',
                    nameLabel: 'Nom du projet', namePlaceholder: 'Détecté automatiquement depuis l\'URL',
                    confirm: 'Cloner',
                },
                deleteProject: {
                    title: 'Supprimer le projet', message: 'Êtes-vous sûr de vouloir supprimer',
                    warning: 'Cette action est irréversible.', confirm: 'Supprimer',
                },
                commit: {
                    title: 'Créer un commit', messageLabel: 'Message de commit *',
                    messagePlaceholder: 'Entrez un message de commit descriptif...',
                    hint: 'Décrivez les modifications que vous commitez', confirm: 'Commiter',
                },
                branch: {
                    title: 'Créer une branche', nameLabel: 'Nom de la branche *',
                    namePlaceholder: 'feature/nouvelle-fonctionnalite',
                    hint: 'Utilisez des minuscules, des chiffres et des tirets',
                    checkout: 'Basculer sur la nouvelle branche', confirm: 'Créer la branche',
                },
                agent: { title: 'Configurer l\'agent', save: 'Enregistrer l\'agent' },
                agentTest: { title: 'Tester la connexion de l\'agent' },
                installUpdate: { title: 'Installer la mise à jour', confirm: 'Installer la mise à jour' },
                keyboard: {
                    title: 'Raccourcis clavier',
                    nav: 'Navigation', actions: 'Actions', git: 'Git', chat: 'Chat',
                },
                confirmAction: { title: 'Confirmer l\'action', message: 'Êtes-vous sûr de vouloir continuer?' },
            },
            notifications: {
                welcome: 'Bienvenue', welcomeMsg: 'Code-Coder WebUI est prêt! Commencez par créer un nouveau projet.',
                systemReady: 'Système prêt', systemReadyMsg: 'Tous les systèmes opérationnels. Connecté au backend.',
                noNotifications: 'Aucune notification', allCaughtUp: 'Tout est à jour!',
            },
        },
    },

    /**
     * Get translated string by dot-notation key
     */
    t(key, fallback) {
        const keys = key.split('.');
        let val = this.translations[this.locale];
        for (const k of keys) {
            val = val?.[k];
            if (val === undefined) break;
        }
        if (val === undefined && this.locale !== 'en') {
            // Fallback to English
            val = this.translations.en;
            for (const k of keys) {
                val = val?.[k];
                if (val === undefined) break;
            }
        }
        return val ?? fallback ?? key;
    },

    /**
     * Set locale and re-apply translations
     */
    setLocale(locale) {
        if (['en', 'de', 'fr'].includes(locale)) {
            this.locale = locale;
            localStorage.setItem('cc-locale', locale);
            document.documentElement.lang = locale;
            this.applyTranslations();
            // Update active state of language buttons
            document.querySelectorAll('.lang-btn').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.lang === locale);
                btn.setAttribute('aria-pressed', btn.dataset.lang === locale);
            });
            return true;
        }
        return false;
    },

    /**
     * Apply translations to all [data-i18n] elements
     */
    applyTranslations() {
        // Text content
        document.querySelectorAll('[data-i18n]').forEach(el => {
            const key = el.dataset.i18n;
            const translated = this.t(key);
            if (translated && translated !== key) {
                el.textContent = translated;
            }
        });
        // Placeholder attributes
        document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
            const key = el.dataset.i18nPlaceholder;
            const translated = this.t(key);
            if (translated && translated !== key) {
                el.placeholder = translated;
            }
        });
        // Title attributes
        document.querySelectorAll('[data-i18n-title]').forEach(el => {
            const key = el.dataset.i18nTitle;
            const translated = this.t(key);
            if (translated && translated !== key) {
                el.title = translated;
            }
        });
        // Aria-label attributes
        document.querySelectorAll('[data-i18n-aria-label]').forEach(el => {
            const key = el.dataset.i18nAriaLabel;
            const translated = this.t(key);
            if (translated && translated !== key) {
                el.setAttribute('aria-label', translated);
            }
        });
    },

    /**
     * Initialize i18n on page load
     */
    init() {
        document.documentElement.lang = this.locale;
        this.applyTranslations();
    },
};
