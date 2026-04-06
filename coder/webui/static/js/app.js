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
    projectsView: null,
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
            'agents': () => this.loadAgents(),
            'roles': () => this.loadRoles(),
            'boss-chat': () => this.loadBossChat(),
            'updates': () => this.loadUpdates(),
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
            'updates': 'Updates',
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
        // Delegate to ProjectsView if available
        if (AppState.projectsView) {
            await AppState.projectsView.loadProjects();
        }
    }

    async loadWorkspace() {
        // Update header with active project name
        this.updateHeaderWithProject();
        
        // Delegate to WorkspaceView
        if (AppState.workspaceView) {
            await AppState.workspaceView.loadWorkspace();
        }
    }

    updateHeaderWithProject() {
        // Update breadcrumb with active project name
        if (AppState.projectsView) {
            AppState.projectsView.updateHeaderProjectName();
        }
    }

    // Note: File tree rendering is now handled by WorkspaceView

    async loadGit() {
        // Delegate to GitManager if available
        if (typeof Git !== 'undefined' && Git) {
            await Git.refresh();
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
            const input = document.getElementById('boss-chat-input');
            if (input) input.focus();
        }, 100);
        
        // Notify boss chat manager of view change
        if (window.BossChatManager) {
            const activeProject = AppState.projectsView?.getActiveProject?.();
            if (activeProject) {
                window.BossChatManager.setProject(activeProject.id);
            }
        }
    }

    loadSettings() {
        // Settings view is static, no dynamic loading needed
    }

    async loadAgents() {
        if (AppState.agentsView) {
            await AppState.agentsView.loadAgents();
        }
    }

    async loadRoles() {
        if (AppState.rolesView) {
            await AppState.rolesView.loadRoles();
        }
    }

    async loadUpdates() {
        // Delegate to UpdatesManager
        if (window.updatesManager) {
            window.updatesManager.checkAllUpdates();
        }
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

        // Chat input (legacy - BossChatManager handles this now)
        const chatInput = document.getElementById('boss-chat-input');
        const chatSend = document.getElementById('boss-chat-send');
        
        // Only add listeners if BossChatManager isn't handling them
        if (chatInput && !window.BossChatManager) {
            chatInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    this.sendChatMessage();
                }
            });
            
            // Auto-resize chat textarea
            chatInput.addEventListener('input', function() {
                this.style.height = 'auto';
                this.style.height = Math.min(this.scrollHeight, 120) + 'px';
            });
        }
        
        if (chatSend && !window.BossChatManager) {
            chatSend.addEventListener('click', () => this.sendChatMessage());
        }

        // New project button
        document.getElementById('btn-new-project')?.addEventListener('click', () => {
            this.showNewProjectModal();
        });

        // Git actions are handled by GitManager

        // Notifications button
        this.initNotifications();

    }

    initNotifications() {
        const btn = document.getElementById('notifications-btn');
        const panel = document.getElementById('notifications-panel');
        const clearBtn = document.getElementById('clear-notifications');
        
        if (btn && panel) {
            // Toggle panel on button click
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                panel.classList.toggle('visible');
                if (panel.classList.contains('visible')) {
                    this.loadNotifications();
                }
            });
            
            // Close on outside click
            document.addEventListener('click', (e) => {
                if (!btn.contains(e.target) && !panel.contains(e.target)) {
                    panel.classList.remove('visible');
                }
            });
            
            // Prevent panel clicks from closing
            panel.addEventListener('click', (e) => {
                e.stopPropagation();
            });
        }
        
        // Clear all notifications
        if (clearBtn) {
            clearBtn.addEventListener('click', () => {
                this.clearNotifications();
            });
        }
        
        // Load initial notifications
        this.loadNotifications();
    }

    loadNotifications() {
        // Get notifications from AppState or use defaults
        let notifications = AppState.notifications || [];
        
        // Add demo notifications if empty
        if (notifications.length === 0) {
            notifications = [
                {
                    id: 1,
                    type: 'info',
                    title: 'Welcome',
                    message: 'Code-Coder WebUI is ready! Start by creating a new project.',
                    time: new Date(),
                    read: false
                },
                {
                    id: 2,
                    type: 'success',
                    title: 'System Ready',
                    message: 'All systems operational. Connected to backend.',
                    time: new Date(Date.now() - 60000),
                    read: true
                }
            ];
            AppState.notifications = notifications;
        }
        
        this.renderNotifications(notifications);
    }

    renderNotifications(notifications) {
        const list = document.getElementById('notifications-list');
        const empty = document.getElementById('notifications-empty');
        
        if (!list) return;
        
        if (notifications.length === 0) {
            list.innerHTML = '';
            empty?.classList.add('visible');
            return;
        }
        
        empty?.classList.remove('visible');
        
        const icons = {
            info: 'info-circle',
            success: 'check-circle',
            warning: 'exclamation-triangle',
            error: 'times-circle'
        };
        
        list.innerHTML = notifications.map(n => `
            <div class="notification-item ${n.read ? '' : 'unread'}" data-id="${n.id}">
                <div class="notification-item-icon ${n.type}">
                    <i class="fas fa-${icons[n.type] || 'info-circle'}"></i>
                </div>
                <div class="notification-item-content">
                    <div class="notification-item-title">${this.escapeHtml(n.title)}</div>
                    <div class="notification-item-message">${this.escapeHtml(n.message)}</div>
                    <div class="notification-item-time">${this.formatTime(n.time)}</div>
                </div>
            </div>
        `).join('');
        
        // Mark as read when clicked
        list.querySelectorAll('.notification-item').forEach(item => {
            item.addEventListener('click', () => {
                const id = parseInt(item.dataset.id);
                this.markAsRead(id);
            });
        });
    }

    markAsRead(id) {
        const notification = AppState.notifications?.find(n => n.id === id);
        if (notification) {
            notification.read = true;
            this.renderNotifications(AppState.notifications);
        }
    }

    clearNotifications() {
        AppState.notifications = [];
        this.renderNotifications([]);
    }

    formatTime(date) {
        if (!date) return 'Unknown';
        const d = new Date(date);
        const now = new Date();
        const diff = now - d;
        
        if (diff < 60000) return 'Just now';
        if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`;
        if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`;
        return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    }

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    async sendChatMessage() {
        // Delegate to BossChatManager if available
        if (window.BossChatManager) {
            await window.BossChatManager.sendMessage();
            return;
        }
        
        // Fallback to legacy implementation
        const input = document.getElementById('boss-chat-input');
        const message = input?.value.trim();
        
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
        const container = document.getElementById('boss-chat-messages');
        if (!container) return;
        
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
        // Delegate to ProjectsView
        if (AppState.projectsView) {
            AppState.projectsView.showAddProjectModal();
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
    const apiBaseUrl = localStorage.getItem('api-base-url') || '/api';
    AppState.api = new APIClient(apiBaseUrl);
    AppState.sse = new SSEManager('');
    
    // Initialize components
    router = new Router();
    Notifications = new NotificationSystem();
    
    // Initialize Views
    AppState.projectsView = new ProjectsView();
    ProjectsViewInstance = AppState.projectsView;
    
    AppState.agentsView = new AgentsView();
    AgentsViewInstance = AppState.agentsView;
    AppState.agentsView.startAutoRefresh();
    
    AppState.rolesView = new RolesView();
    RolesViewInstance = AppState.rolesView;
    AppState.rolesView.startAutoRefresh();
    
    // Initialize WorkspaceView (will be assigned when DOM is ready)
    if (typeof WorkspaceViewInstance !== 'undefined') {
        AppState.workspaceView = WorkspaceViewInstance;
    }
    
    const uiHandlers = new UIHandlers();
    connectionManager = new ConnectionManager();
    
    // Start connection monitoring
    connectionManager.startMonitoring();
    
    // Show welcome notification
    Notifications.info('Welcome to Code-Coder WebUI', 3000);
    
    // Setup SSE connections for real-time updates
    setupRealtimeUpdates();
    
    // Start auto-refresh for projects
    AppState.projectsView.startAutoRefresh();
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
    if (AppState.projectsView) {
        AppState.projectsView.stopAutoRefresh();
    }
    if (AppState.agentsView) {
        AppState.agentsView.stopAutoRefresh();
    }
    if (AppState.rolesView) {
        AppState.rolesView.stopAutoRefresh();
    }
});
