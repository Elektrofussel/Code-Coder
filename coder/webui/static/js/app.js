/**
 * Code-Coder WebUI - Main Application
 * SPA Router, Event Handling, and UI Management
 */

// ============================================
// Global State
// ============================================
const AppState = {
    currentView: 'dashboard',
    currentProject: null,
    isSidebarOpen: true,
    notifications: [],
    api: null,
    sse: null,
    editor: {
        openFiles: [],
        activeFile: null,
    },
    chat: {
        messages: [],
        isStreaming: false,
    },
};

// ============================================
// Router
// ============================================
class Router {
    constructor() {
        this.routes = {
            'dashboard': () => this.loadDashboard(),
            'projects': () => this.loadProjects(),
            'workspace': () => this.loadWorkspace(),
            'git': () => this.loadGit(),
            'orchestrator': () => this.loadOrchestrator(),
            'boss-chat': () => this.loadBossChat(),
            'settings': () => this.loadSettings(),
        };
        this.init();
    }

    init() {
        // Handle hash changes
        window.addEventListener('hashchange', () => this.handleRoute());
        
        // Handle initial load
        document.addEventListener('DOMContentLoaded', () => this.handleRoute());
        
        // Handle popstate for back/forward buttons
        window.addEventListener('popstate', () => this.handleRoute());
    }

    handleRoute() {
        const hash = window.location.hash.slice(1) || 'dashboard';
        const viewName = hash.split('/')[0];
        
        if (this.routes[viewName]) {
            this.switchView(viewName);
            this.routes[viewName]();
        } else {
            this.navigate('dashboard');
        }
    }

    switchView(viewName) {
        // Update state
        AppState.currentView = viewName;
        
        // Update sidebar navigation
        document.querySelectorAll('.nav-item').forEach(item => {
            item.classList.remove('active');
            if (item.dataset.view === viewName) {
                item.classList.add('active');
            }
        });
        
        // Update view visibility
        document.querySelectorAll('.view').forEach(view => {
            view.classList.remove('active');
        });
        
        const targetView = document.getElementById(`view-${viewName}`);
        if (targetView) {
            targetView.classList.add('active');
        }
        
        // Update breadcrumb
        this.updateBreadcrumb(viewName);
        
        // Close sidebar on mobile
        if (window.innerWidth <= 768) {
            document.getElementById('sidebar').classList.remove('open');
        }
    }

    navigate(viewName) {
        window.location.hash = viewName;
    }

    updateBreadcrumb(viewName) {
        const breadcrumb = document.getElementById('breadcrumb');
        const titles = {
            'dashboard': 'Dashboard',
            'projects': 'Projects',
            'workspace': 'Workspace',
            'git': 'Git',
            'orchestrator': 'Orchestrator',
            'boss-chat': 'Boss Chat',
            'settings': 'Settings',
        };
        breadcrumb.innerHTML = `<span>${titles[viewName] || viewName}</span>`;
    }

    // ============================================
    // View Loaders
    // ============================================
    
    async loadDashboard() {
        try {
            const [projects, agents, gitStatus] = await Promise.all([
                AppState.api.getProjects().catch(() => []),
                AppState.api.getAgents().catch(() => []),
                AppState.api.getGitStatus().catch(() => null),
            ]);

            document.getElementById('stat-projects').textContent = projects.length || 0;
            document.getElementById('stat-agents').textContent = 
                agents.filter(a => a.status === 'running').length || 0;
            document.getElementById('stat-tasks').textContent = '-';
            document.getElementById('stat-git').textContent = 
                gitStatus?.modified?.length || 0;

            // Load recent activity
            this.loadRecentActivity();
        } catch (error) {
            console.error('Failed to load dashboard:', error);
            Notifications.error('Failed to load dashboard data');
        }
    }

    async loadRecentActivity() {
        const activityList = document.getElementById('activity-list');
        activityList.innerHTML = `
            <div class="activity-item">
                <i class="fas fa-info-circle"></i>
                <span>No recent activity</span>
            </div>
        `;
    }

    async loadProjects() {
        const grid = document.getElementById('projects-grid');
        grid.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading projects...</span></div>';
        
        try {
            const projects = await AppState.api.getProjects();
            
            if (projects.length === 0) {
                grid.innerHTML = `
                    <div class="empty-state" style="grid-column: 1 / -1;">
                        <i class="fas fa-folder-open"></i>
                        <p>No projects yet</p>
                        <button class="btn btn-primary" onclick="document.getElementById('btn-new-project').click()">
                            Create your first project
                        </button>
                    </div>
                `;
                return;
            }
            
            grid.innerHTML = projects.map(project => `
                <div class="card project-card" data-project-id="${project.id}">
                    <div class="card-header">
                        <i class="fas fa-folder"></i>
                        <h3>${this.escapeHtml(project.name)}</h3>
                    </div>
                    <div class="card-body">
                        <p class="project-description">${this.escapeHtml(project.description || 'No description')}</p>
                        <div class="project-meta">
                            <span><i class="fas fa-clock"></i> ${this.formatDate(project.updated_at)}</span>
                        </div>
                        <div class="project-actions">
                            <button class="btn btn-primary" onclick="router.openProject('${project.id}')">
                                <i class="fas fa-folder-open"></i> Open
                            </button>
                        </div>
                    </div>
                </div>
            `).join('');
        } catch (error) {
            console.error('Failed to load projects:', error);
            grid.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1;">
                    <i class="fas fa-exclamation-circle"></i>
                    <p>Failed to load projects</p>
                </div>
            `;
        }
    }

    openProject(projectId) {
        AppState.currentProject = projectId;
        this.navigate('workspace');
        Notifications.success('Project opened');
    }

    async loadWorkspace() {
        const fileTree = document.getElementById('file-tree');
        fileTree.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i></div>';
        
        try {
            const workspace = await AppState.api.getWorkspace();
            this.renderFileTree(workspace, fileTree);
        } catch (error) {
            console.error('Failed to load workspace:', error);
            fileTree.innerHTML = '<div class="empty-state"><p>Failed to load workspace</p></div>';
        }
    }

    renderFileTree(items, container, level = 0) {
        container.innerHTML = '';
        
        items.forEach(item => {
            const element = document.createElement('div');
            element.className = `file-tree-item ${item.type}`;
            element.style.paddingLeft = `${level * 16 + 8}px`;
            element.innerHTML = `
                <i class="fas fa-${item.type === 'directory' ? 'folder' : 'file'}"></i>
                <span>${this.escapeHtml(item.name)}</span>
            `;
            
            if (item.type === 'directory') {
                element.addEventListener('click', () => {
                    element.classList.toggle('expanded');
                });
            } else {
                element.addEventListener('click', () => {
                    this.openFile(item.path);
                });
            }
            
            container.appendChild(element);
        });
    }

    openFile(path) {
        console.log('Opening file:', path);
        // TODO: Implement file opening
    }

    async loadGit() {
        const changesList = document.getElementById('git-changes');
        changesList.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading git status...</span></div>';
        
        try {
            const [status, branches, currentBranch] = await Promise.all([
                AppState.api.getGitStatus(),
                AppState.api.getGitBranches(),
                AppState.api.getCurrentBranch(),
            ]);
            
            // Update branch selector
            const branchSelect = document.getElementById('git-branch-select');
            branchSelect.innerHTML = branches.map(b => 
                `<option value="${b.name}" ${b.name === currentBranch ? 'selected' : ''}>${b.name}</option>`
            ).join('');
            
            // Update stats
            document.getElementById('git-ahead').textContent = status.ahead || 0;
            document.getElementById('git-behind').textContent = status.behind || 0;
            
            // Render changes
            const changes = [
                ...(status.modified || []).map(f => ({ path: f, status: 'modified' })),
                ...(status.added || []).map(f => ({ path: f, status: 'added' })),
                ...(status.deleted || []).map(f => ({ path: f, status: 'deleted' })),
            ];
            
            if (changes.length === 0) {
                changesList.innerHTML = `
                    <div class="empty-state">
                        <i class="fas fa-check-circle"></i>
                        <p>No changes</p>
                        <small>Working tree is clean</small>
                    </div>
                `;
            } else {
                changesList.innerHTML = changes.map(c => `
                    <div class="file-change ${c.status}">
                        <i class="fas fa-${c.status === 'added' ? 'plus' : c.status === 'deleted' ? 'minus' : 'circle'}"></i>
                        <span>${this.escapeHtml(c.path)}</span>
                    </div>
                `).join('');
            }
        } catch (error) {
            console.error('Failed to load git status:', error);
            changesList.innerHTML = '<div class="empty-state"><p>Failed to load git status</p></div>';
        }
    }

    async loadOrchestrator() {
        const workflowsList = document.getElementById('workflows-list');
        const agentsList = document.getElementById('agents-list');
        
        workflowsList.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading workflows...</span></div>';
        agentsList.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading agents...</span></div>';
        
        try {
            const [workflows, agents] = await Promise.all([
                AppState.api.getWorkflows(),
                AppState.api.getAgents(),
            ]);
            
            workflowsList.innerHTML = workflows.length === 0 
                ? '<div class="empty-state"><p>No active workflows</p></div>'
                : workflows.map(w => `
                    <div class="workflow-item">
                        <div class="workflow-info">
                            <span class="workflow-name">${this.escapeHtml(w.name)}</span>
                            <span class="workflow-status ${w.status}">${w.status}</span>
                        </div>
                    </div>
                `).join('');
            
            agentsList.innerHTML = agents.length === 0
                ? '<div class="empty-state"><p>No active agents</p></div>'
                : agents.map(a => `
                    <div class="agent-item">
                        <div class="agent-info">
                            <span class="agent-name">${this.escapeHtml(a.name || a.type)}</span>
                            <span class="agent-status ${a.status}">${a.status}</span>
                        </div>
                    </div>
                `).join('');
        } catch (error) {
            console.error('Failed to load orchestrator:', error);
        }
    }

    loadBossChat() {
        // Focus input when view loads
        setTimeout(() => {
            const input = document.getElementById('chat-input');
            if (input) input.focus();
        }, 100);
    }

    loadSettings() {
        // Settings view is static, no dynamic loading needed
    }

    // ============================================
    // Utilities
    // ============================================
    
    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    formatDate(date) {
        if (!date) return 'Unknown';
        const d = new Date(date);
        return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
    }
}

// ============================================
// Notification System
// ============================================
class NotificationSystem {
    constructor() {
        this.container = document.getElementById('notification-container');
        this.notifications = [];
    }

    show(message, type = 'info', duration = 5000) {
        const id = Date.now().toString();
        const notification = document.createElement('div');
        notification.className = `notification ${type}`;
        notification.id = `notification-${id}`;
        
        const icons = {
            success: 'check-circle',
            error: 'times-circle',
            warning: 'exclamation-triangle',
            info: 'info-circle',
        };
        
        notification.innerHTML = `
            <i class="fas fa-${icons[type]} notification-icon"></i>
            <div class="notification-content">
                <div class="notification-message">${message}</div>
            </div>
            <button class="notification-close" onclick="Notifications.dismiss('${id}')">
                <i class="fas fa-times"></i>
            </button>
        `;
        
        this.container.appendChild(notification);
        this.notifications.push(id);
        
        // Update badge
        this.updateBadge();
        
        // Auto-dismiss
        if (duration > 0) {
            setTimeout(() => this.dismiss(id), duration);
        }
        
        return id;
    }

    success(message, duration) {
        return this.show(message, 'success', duration);
    }

    error(message, duration) {
        return this.show(message, 'error', duration);
    }

    warning(message, duration) {
        return this.show(message, 'warning', duration);
    }

    info(message, duration) {
        return this.show(message, 'info', duration);
    }

    dismiss(id) {
        const notification = document.getElementById(`notification-${id}`);
        if (notification) {
            notification.classList.add('removing');
            setTimeout(() => {
                notification.remove();
                this.notifications = this.notifications.filter(n => n !== id);
                this.updateBadge();
            }, 300);
        }
    }

    updateBadge() {
        const badge = document.getElementById('notification-badge');
        if (badge) {
            badge.textContent = this.notifications.length;
            badge.style.display = this.notifications.length > 0 ? 'block' : 'none';
        }
    }
}

// ============================================
// UI Event Handlers
// ============================================
class UIHandlers {
    constructor() {
        this.init();
    }

    init() {
        // Sidebar toggle
        document.getElementById('sidebar-toggle')?.addEventListener('click', () => {
            document.getElementById('sidebar').classList.toggle('open');
        });

        // Settings navigation
        document.querySelectorAll('.settings-nav-item').forEach(item => {
            item.addEventListener('click', (e) => {
                const target = e.currentTarget;
                const sectionId = target.dataset.settings;
                
                // Update nav
                document.querySelectorAll('.settings-nav-item').forEach(nav => nav.classList.remove('active'));
                target.classList.add('active');
                
                // Update section
                document.querySelectorAll('.settings-section').forEach(section => section.classList.remove('active'));
                document.getElementById(`settings-${sectionId}`).classList.add('active');
            });
        });

        // Chat input
        const chatInput = document.getElementById('chat-input');
        const chatSend = document.getElementById('chat-send');
        
        chatInput?.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                this.sendChatMessage();
            }
        });
        
        chatSend?.addEventListener('click', () => this.sendChatMessage());

        // New project button
        document.getElementById('btn-new-project')?.addEventListener('click', () => {
            this.showNewProjectModal();
        });

        // Git actions
        document.getElementById('git-stage-all')?.addEventListener('click', async () => {
            try {
                await AppState.api.stageFiles();
                Notifications.success('All files staged');
                router.loadGit();
            } catch (error) {
                Notifications.error('Failed to stage files');
            }
        });

        document.getElementById('git-commit')?.addEventListener('click', () => {
            this.showCommitModal();
        });

        // Notifications button
        document.getElementById('notifications-btn')?.addEventListener('click', () => {
            // TODO: Show notifications panel
        });

        // Auto-resize chat textarea
        chatInput?.addEventListener('input', function() {
            this.style.height = 'auto';
            this.style.height = Math.min(this.scrollHeight, 120) + 'px';
        });
    }

    async sendChatMessage() {
        const input = document.getElementById('chat-input');
        const message = input.value.trim();
        
        if (!message || AppState.chat.isStreaming) return;
        
        // Add user message
        this.addChatMessage(message, 'user');
        input.value = '';
        input.style.height = 'auto';
        
        // Show loading
        AppState.chat.isStreaming = true;
        const loadingId = this.addChatMessage('<i class="fas fa-circle-notch fa-spin"></i> Thinking...', 'system');
        
        try {
            const response = await AppState.api.sendBossChat(message);
            
            // Remove loading and add response
            document.getElementById(`msg-${loadingId}`)?.remove();
            this.addChatMessage(response.message || response.content || 'No response', 'system');
        } catch (error) {
            document.getElementById(`msg-${loadingId}`)?.remove();
            this.addChatMessage('Sorry, I encountered an error. Please try again.', 'system');
            Notifications.error('Failed to send message');
        } finally {
            AppState.chat.isStreaming = false;
        }
    }

    addChatMessage(text, role) {
        const container = document.getElementById('chat-messages');
        const id = Date.now();
        const messageDiv = document.createElement('div');
        messageDiv.className = `chat-message ${role}`;
        messageDiv.id = `msg-${id}`;
        
        const isUser = role === 'user';
        messageDiv.innerHTML = `
            <div class="message-avatar">
                <i class="fas fa-${isUser ? 'user' : 'robot'}"></i>
            </div>
            <div class="message-content">
                <div class="message-header">
                    <span class="message-author">${isUser ? 'You' : 'Boss'}</span>
                    <span class="message-time">${new Date().toLocaleTimeString()}</span>
                </div>
                <div class="message-text">${text}</div>
            </div>
        `;
        
        container.appendChild(messageDiv);
        container.scrollTop = container.scrollHeight;
        
        return id;
    }

    showNewProjectModal() {
        // TODO: Implement modal
        const name = prompt('Enter project name:');
        if (name) {
            AppState.api.createProject(name)
                .then(() => {
                    Notifications.success('Project created successfully');
                    router.loadProjects();
                })
                .catch(() => Notifications.error('Failed to create project'));
        }
    }

    showCommitModal() {
        const message = prompt('Enter commit message:');
        if (message) {
            AppState.api.commit(message)
                .then(() => {
                    Notifications.success('Changes committed');
                    router.loadGit();
                })
                .catch(() => Notifications.error('Failed to commit'));
        }
    }
}

// ============================================
// Connection Manager
// ============================================
class ConnectionManager {
    constructor() {
        this.statusElement = document.getElementById('connection-status');
        this.isConnected = false;
        this.checkInterval = null;
    }

    async checkConnection() {
        try {
            const healthy = await AppState.api.healthCheck();
            this.setStatus(healthy);
        } catch {
            this.setStatus(false);
        }
    }

    setStatus(connected) {
        this.isConnected = connected;
        const dot = this.statusElement.querySelector('.status-dot');
        const text = this.statusElement.querySelector('.status-text');
        
        if (connected) {
            dot.classList.remove('disconnected');
            text.textContent = 'Connected';
        } else {
            dot.classList.add('disconnected');
            text.textContent = 'Disconnected';
        }
    }

    startMonitoring() {
        this.checkConnection();
        this.checkInterval = setInterval(() => this.checkConnection(), 30000);
    }

    stopMonitoring() {
        if (this.checkInterval) {
            clearInterval(this.checkInterval);
        }
    }
}

// ============================================
// Initialize Application
// ============================================
let router;
let Notifications;
let connectionManager;

function initApp() {
    // Initialize API client
    const apiBaseUrl = localStorage.getItem('api-base-url') || 'http://localhost:8000/api/v1';
    AppState.api = new APIClient(apiBaseUrl);
    AppState.sse = new SSEManager(apiBaseUrl.replace('/api/v1', ''));
    
    // Initialize components
    router = new Router();
    Notifications = new NotificationSystem();
    const uiHandlers = new UIHandlers();
    connectionManager = new ConnectionManager();
    
    // Start connection monitoring
    connectionManager.startMonitoring();
    
    // Show welcome notification
    Notifications.info('Welcome to Code-Coder WebUI', 3000);
    
    // Setup SSE connections for real-time updates
    setupRealtimeUpdates();
}

function setupRealtimeUpdates() {
    // Connect to notifications stream
    try {
        AppState.sse.connectNotifications(
            (data) => {
                if (data.type === 'info') Notifications.info(data.message);
                else if (data.type === 'success') Notifications.success(data.message);
                else if (data.type === 'warning') Notifications.warning(data.message);
                else if (data.type === 'error') Notifications.error(data.message);
            },
            (error) => console.error('SSE error:', error)
        );
    } catch (error) {
        console.warn('Failed to connect to notifications stream:', error);
    }
}

// Start the application when DOM is ready
document.addEventListener('DOMContentLoaded', initApp);

// Handle window resize for responsive sidebar
window.addEventListener('resize', () => {
    if (window.innerWidth > 768) {
        document.getElementById('sidebar').classList.remove('open');
    }
});

// Cleanup on page unload
window.addEventListener('beforeunload', () => {
    if (AppState.sse) {
        AppState.sse.disconnectAll();
    }
    if (connectionManager) {
        connectionManager.stopMonitoring();
    }
});
