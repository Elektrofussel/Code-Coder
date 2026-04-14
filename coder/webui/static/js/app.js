/**
 * Code-Coder WebUI - Main Application
 * SPA Router, Event Handling, and UI Management
 * Enhanced UX Features: Toast notifications, loading overlays, keyboard shortcuts, tooltips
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
    isLoading: false,
};

function t(key, fallback = null, vars = null) {
    let value = window.I18n ? I18n.t(key, fallback) : (fallback ?? key);
    if (vars && typeof value === 'string') {
        for (const [name, replacement] of Object.entries(vars)) {
            value = value.replaceAll(`{${name}}`, replacement);
        }
    }
    return value;
}

window.t = t;

// ============================================
// Toast Notification System
// ============================================
class ToastNotificationSystem {
    constructor() {
        this.container = document.getElementById('toast-container');
        this.toasts = new Map();
        this.defaultDuration = 5000;
        this.maxToasts = 5;
    }

    /**
     * Show a toast notification
     * @param {string} message - The message to display
     * @param {Object} options - Configuration options
     * @param {string} options.type - Toast type: 'success', 'error', 'warning', 'info'
     * @param {string} options.title - Optional title
     * @param {number} options.duration - Duration in milliseconds (0 for persistent)
     * @param {boolean} options.showClose - Show close button
     * @param {Function} options.onClose - Callback when toast is closed
     */
    show(message, options = {}) {
        const {
            type = 'info',
            title = null,
            duration = this.defaultDuration,
            showClose = true,
            onClose = null
        } = options;

        // Limit number of toasts
        if (this.toasts.size >= this.maxToasts) {
            const oldestToast = this.toasts.keys().next().value;
            this.dismiss(oldestToast);
        }

        const id = `toast-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
        const toast = document.createElement('div');
        toast.className = `toast ${type}`;
        toast.id = id;
        toast.setAttribute('role', 'alert');
        toast.setAttribute('aria-live', 'polite');

        const icons = {
            success: 'check-circle',
            error: 'times-circle',
            warning: 'exclamation-triangle',
            info: 'info-circle',
        };

        const titles = {
            success: t('common.success', 'Success'),
            error: t('common.error', 'Error'),
            warning: t('common.warning', 'Warning'),
            info: t('common.info', 'Info'),
        };

        const displayTitle = title || titles[type];

        toast.innerHTML = `
            <i class="fas fa-${icons[type]} toast-icon" aria-hidden="true"></i>
            <div class="toast-content">
                <div class="toast-title">${this.escapeHtml(displayTitle)}</div>
                <div class="toast-message">${this.escapeHtml(message)}</div>
            </div>
            ${showClose ? `
                <button class="toast-close" aria-label="Close notification" onclick="Toasts.dismiss('${id}')">
                    <i class="fas fa-times" aria-hidden="true"></i>
                </button>
            ` : ''}
        `;

        this.container.appendChild(toast);
        this.toasts.set(id, { element: toast, onClose });

        // Auto-dismiss
        if (duration > 0) {
            setTimeout(() => this.dismiss(id), duration);
        }

        return id;
    }

    success(message, options = {}) {
        return this.show(message, { ...options, type: 'success' });
    }

    error(message, options = {}) {
        return this.show(message, { ...options, type: 'error', duration: 8000 });
    }

    warning(message, options = {}) {
        return this.show(message, { ...options, type: 'warning', duration: 6000 });
    }

    info(message, options = {}) {
        return this.show(message, { ...options, type: 'info' });
    }

    dismiss(id) {
        const toastData = this.toasts.get(id);
        if (!toastData) return;

        const { element, onClose } = toastData;
        element.classList.add('removing');

        setTimeout(() => {
            element.remove();
            this.toasts.delete(id);
            if (onClose) onClose();
        }, 300);
    }

    dismissAll() {
        this.toasts.forEach((_, id) => this.dismiss(id));
    }

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
}

// ============================================
// Loading Overlay
// ============================================
class LoadingOverlay {
    constructor() {
        this.overlay = document.getElementById('loading-overlay');
        this.textElement = document.getElementById('loading-text');
        this.loadingStack = [];
        // Sync initial state - hide overlay if stack is empty
        this.updateOverlay();
    }

    /**
     * Show loading overlay
     * @param {string} message - Loading message
     * @param {Object} options - Configuration options
     * @param {boolean} options.cancelable - Whether to show cancel button
     * @param {Function} options.onCancel - Callback when cancelled
     */
    show(message = 'Loading...', options = {}) {
        const { cancelable = false, onCancel = null } = options;

        this.loadingStack.push({ message, cancelable, onCancel });
        this.updateOverlay();

        return {
            update: (newMessage) => this.updateMessage(newMessage),
            hide: () => this.hide()
        };
    }

    hide() {
        this.loadingStack.pop();
        this.updateOverlay();
    }

    updateMessage(message) {
        if (this.loadingStack.length > 0) {
            this.loadingStack[this.loadingStack.length - 1].message = message;
            this.textElement.textContent = message;
        }
    }

    updateOverlay() {
        if (this.loadingStack.length === 0) {
            this.overlay.classList.remove('active');
            AppState.isLoading = false;
            return;
        }

        const current = this.loadingStack[this.loadingStack.length - 1];
        this.textElement.textContent = current.message;
        this.overlay.classList.add('active');
        AppState.isLoading = true;
    }

    /**
     * Execute a function with loading overlay
     * @param {Function} fn - Async function to execute
     * @param {string} message - Loading message
     * @param {Object} options - Configuration options
     */
    async withLoading(fn, message = 'Loading...', options = {}) {
        this.show(message, options);
        try {
            return await fn();
        } finally {
            this.hide();
        }
    }
}

// ============================================
// Confirmation Dialog
// ============================================
class ConfirmationDialog {
    constructor() {
        this.modal = document.getElementById('confirm-modal');
        this.titleElement = document.getElementById('confirm-title');
        this.messageElement = document.getElementById('confirm-message');
        this.warningElement = document.getElementById('confirm-warning');
        this.actionBtn = document.getElementById('confirm-action-btn');
        this.currentResolve = null;

        this.init();
    }

    init() {
        // Close on overlay click
        this.modal.querySelector('.modal-overlay').addEventListener('click', () => {
            this.close(false);
        });

        // Close buttons
        this.modal.querySelectorAll('[data-close-modal]').forEach(btn => {
            btn.addEventListener('click', () => this.close(false));
        });

        // Action button
        this.actionBtn.addEventListener('click', () => this.close(true));

        // Escape key
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && this.modal.classList.contains('active')) {
                this.close(false);
            }
        });
    }

    /**
     * Show confirmation dialog
     * @param {string} message - Confirmation message
     * @param {Object} options - Configuration options
     * @param {string} options.title - Dialog title
     * @param {string} options.confirmText - Text for confirm button
     * @param {string} options.confirmClass - CSS class for confirm button
     * @param {boolean} options.isDanger - Whether this is a dangerous action
     * @returns {Promise<boolean>} - User's choice
     */
    confirm(message, options = {}) {
        const {
            title = t('modals.confirmAction.title', 'Confirm Action'),
            confirmText = t('common.confirm', 'Confirm'),
            confirmClass = 'btn-primary',
            isDanger = false
        } = options;

        return new Promise((resolve) => {
            this.currentResolve = resolve;

            this.titleElement.innerHTML = `<i class="fas fa-${isDanger ? 'exclamation-triangle' : 'question-circle'}" aria-hidden="true"></i> ${this.escapeHtml(title)}`;
            this.messageElement.textContent = message;
            this.actionBtn.textContent = confirmText;
            this.actionBtn.className = `btn ${isDanger ? 'btn-danger' : confirmClass}`;
            this.warningElement.style.display = isDanger ? 'flex' : 'none';

            this.modal.classList.add('active');
            this.actionBtn.focus();
        });
    }

    /**
     * Show delete confirmation dialog
     * @param {string} itemName - Name of item to delete
     * @returns {Promise<boolean>} - User's choice
     */
    async confirmDelete(itemName) {
        return this.confirm(`Are you sure you want to delete "${itemName}"?`, {
            title: t('modals.deleteProject.title', 'Delete Project'),
            confirmText: t('common.delete', 'Delete'),
            isDanger: true
        });
    }

    close(result) {
        this.modal.classList.remove('active');
        if (this.currentResolve) {
            this.currentResolve(result);
            this.currentResolve = null;
        }
    }

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
}

// ============================================
// Keyboard Shortcuts Manager
// ============================================
class KeyboardShortcutsManager {
    constructor() {
        this.shortcuts = new Map();
        this.isModalOpen = false;
        this.init();
    }

    init() {
        document.addEventListener('keydown', (e) => this.handleKeydown(e));

        // Modal shortcuts
        document.querySelectorAll('.modal').forEach(modal => {
            modal.addEventListener('click', () => {
                this.isModalOpen = document.querySelector('.modal.active') !== null;
            });
        });

        // Register default shortcuts
        this.registerDefaults();
    }

    registerDefaults() {
        // Navigation shortcuts
        this.register('Alt+1', () => router.navigate('dashboard'), 'Dashboard');
        this.register('Alt+2', () => router.navigate('projects'), 'Projects');
        this.register('Alt+3', () => router.navigate('workspace'), 'Workspace');
        this.register('Alt+4', () => router.navigate('git'), 'Git');
        this.register('Alt+5', () => router.navigate('orchestrator'), 'Orchestrator');
        this.register('Alt+6', () => router.navigate('agents'), 'Agents');
        this.register('Alt+7', () => router.navigate('roles'), 'Roles');
        this.register('Alt+8', () => router.navigate('boss-chat'), 'Boss Chat');
        this.register('Alt+9', () => router.navigate('updates'), 'Updates');
        this.register('Alt+0', () => router.navigate('settings'), 'Settings');

        // General shortcuts
        this.register('Alt+b', () => this.toggleSidebar(), 'Toggle Sidebar');
        this.register('Alt+n', () => this.toggleNotifications(), 'Toggle Notifications');
        this.register('?', () => this.showShortcutsModal(), 'Show Shortcuts');
        this.register('Escape', () => this.handleEscape(), 'Close modal/panel');

        // Refresh shortcuts
        this.register('F5', (e) => {
            e.preventDefault();
            this.refreshCurrentView();
        }, 'Refresh');
        this.register('Ctrl+r', (e) => {
            e.preventDefault();
            this.refreshCurrentView();
        }, 'Refresh');
        this.register('Ctrl+Shift+r', (e) => {
            e.preventDefault();
            this.refreshCurrentView();
        }, 'Refresh');

        // Search shortcut
        this.register('Ctrl+k', (e) => {
            e.preventDefault();
            this.focusSearch();
        }, 'Focus Search');

        // New project shortcut
        this.register('Ctrl+n', (e) => {
            e.preventDefault();
            if (AppState.currentView === 'projects') {
                AppState.projectsView?.showAddProjectModal?.();
            }
        }, 'New Project');
    }

    register(key, handler, description = '') {
        const normalizedKey = this.normalizeKey(key);
        this.shortcuts.set(normalizedKey, { handler, description, key });
    }

    unregister(key) {
        const normalizedKey = this.normalizeKey(key);
        this.shortcuts.delete(normalizedKey);
    }

    handleKeydown(e) {
        // Don't trigger shortcuts when typing in input fields (unless it's Escape or specific combos)
        const target = e.target;
        const isInput = target.tagName === 'INPUT' || target.tagName === 'TEXTAREA';
        const isModalOpen = document.querySelector('.modal.active') !== null;

        // Always allow Escape
        if (e.key === 'Escape') {
            this.handleEscape();
            return;
        }

        // Allow ? shortcut even in inputs (but check for shift)
        if (e.key === '?' && !e.shiftKey) return;

        // Don't trigger shortcuts in inputs unless it has a modifier
        if (isInput && !e.ctrlKey && !e.altKey && !e.metaKey) return;

        const normalizedKey = this.normalizeKeyFromEvent(e);
        const shortcut = this.shortcuts.get(normalizedKey);

        if (shortcut) {
            e.preventDefault();
            shortcut.handler(e);
        }
    }

    normalizeKey(key) {
        return key.toLowerCase().replace(/\s+/g, '');
    }

    normalizeKeyFromEvent(e) {
        const parts = [];
        if (e.ctrlKey) parts.push('ctrl');
        if (e.altKey) parts.push('alt');
        if (e.shiftKey) parts.push('shift');
        if (e.metaKey) parts.push('meta');

        let key = e.key;
        if (key === ' ') key = 'space';
        parts.push(key.toLowerCase());

        return parts.join('+');
    }

    toggleSidebar() {
        document.getElementById('sidebar').classList.toggle('open');
    }

    toggleNotifications() {
        const panel = document.getElementById('notifications-panel');
        panel.classList.toggle('visible');
    }

    showShortcutsModal() {
        const modal = document.getElementById('keyboard-shortcuts-modal');
        if (!modal) return;
        modal.classList.add('active');
    }

    handleEscape() {
        // Close any open modals first
        const openModal = document.querySelector('.modal.active');
        if (openModal) {
            openModal.classList.remove('active');
            return;
        }

        // Close notifications panel
        const panel = document.getElementById('notifications-panel');
        if (!panel) return;
        if (panel.classList.contains('visible')) {
            panel.classList.remove('visible');
            return;
        }

        // Close diff panel
        const diffPanel = document.getElementById('git-diff-panel');
        if (!diffPanel) return;
        if (diffPanel.classList.contains('active')) {
            diffPanel.classList.remove('active');
            return;
        }
    }

    refreshCurrentView() {
        const refreshBtn = document.querySelector('.view.active .btn [class*="sync"]');
        if (refreshBtn) {
            refreshBtn.closest('button').click();
        } else {
            // Reload current view data
            router.handleRoute();
        }
    }

    focusSearch() {
        const searchInput = document.querySelector('.view.active input[type="text"][placeholder*="Search"]');
        if (searchInput) {
            searchInput.focus();
            searchInput.select();
        }
    }

    getAllShortcuts() {
        const grouped = {};
        this.shortcuts.forEach((value, key) => {
            if (!grouped[value.description]) {
                grouped[value.description] = [];
            }
            grouped[value.description].push(value.key);
        });
        return grouped;
    }
}

// ============================================
// Tooltip Manager
// ============================================
class TooltipManager {
    constructor() {
        this.container = document.getElementById('tooltip-container');
        this.currentTooltip = null;
        this.hoverTimeout = null;
        this.hideTimeout = null;
        this.showDelay = 500;
        this.hideDelay = 100;

        this.init();
    }

    init() {
        // Use event delegation for better performance
        document.addEventListener('mouseover', (e) => this.handleMouseOver(e));
        document.addEventListener('mouseout', (e) => this.handleMouseOut(e));
        document.addEventListener('focusin', (e) => this.handleFocus(e));
        document.addEventListener('focusout', (e) => this.handleBlur(e));
    }

    handleMouseOver(e) {
        const target = e.target.closest('[title]');
        if (!target) return;

        const title = target.getAttribute('title');
        if (!title) return;

        // Store title and remove to prevent native tooltip
        target.dataset.tooltip = title;
        target.removeAttribute('title');

        this.hoverTimeout = setTimeout(() => {
            this.show(target, title);
        }, this.showDelay);
    }

    handleMouseOut(e) {
        clearTimeout(this.hoverTimeout);

        const target = e.target.closest('[data-tooltip]');
        if (target) {
            // Restore title attribute
            target.setAttribute('title', target.dataset.tooltip);
            delete target.dataset.tooltip;
        }

        this.scheduleHide();
    }

    handleFocus(e) {
        const target = e.target.closest('[title]');
        if (!target) return;

        const title = target.getAttribute('title');
        if (!title) return;

        target.dataset.tooltip = title;
        target.removeAttribute('title');
        this.show(target, title);
    }

    handleBlur(e) {
        const target = e.target.closest('[data-tooltip]');
        if (target) {
            target.setAttribute('title', target.dataset.tooltip);
            delete target.dataset.tooltip;
        }
        this.hide();
    }

    show(target, text) {
        this.hide();

        const tooltip = document.createElement('div');
        tooltip.className = 'tooltip';
        tooltip.textContent = text;
        tooltip.setAttribute('role', 'tooltip');

        // Position tooltip
        const rect = target.getBoundingClientRect();
        const placement = this.calculatePlacement(rect);

        tooltip.dataset.placement = placement;
        this.container.appendChild(tooltip);

        // Position after appending to get dimensions
        const tooltipRect = tooltip.getBoundingClientRect();
        const position = this.calculatePosition(rect, tooltipRect, placement);

        tooltip.style.left = `${position.x}px`;
        tooltip.style.top = `${position.y}px`;

        this.currentTooltip = tooltip;

        // Clear hide timeout if mouse is over tooltip
        tooltip.addEventListener('mouseenter', () => clearTimeout(this.hideTimeout));
        tooltip.addEventListener('mouseleave', () => this.scheduleHide());
    }

    calculatePlacement(targetRect) {
        const spacing = 8;
        const placements = ['top', 'bottom', 'left', 'right'];
        const viewport = {
            width: window.innerWidth,
            height: window.innerHeight
        };

        // Prefer top placement
        if (targetRect.top > 50) return 'top';
        if (targetRect.bottom < viewport.height - 50) return 'bottom';
        if (targetRect.left > 100) return 'left';
        if (targetRect.right < viewport.width - 100) return 'right';

        return 'top';
    }

    calculatePosition(targetRect, tooltipRect, placement) {
        const spacing = 8;
        let x, y;

        switch (placement) {
            case 'top':
                x = targetRect.left + (targetRect.width - tooltipRect.width) / 2;
                y = targetRect.top - tooltipRect.height - spacing;
                break;
            case 'bottom':
                x = targetRect.left + (targetRect.width - tooltipRect.width) / 2;
                y = targetRect.bottom + spacing;
                break;
            case 'left':
                x = targetRect.left - tooltipRect.width - spacing;
                y = targetRect.top + (targetRect.height - tooltipRect.height) / 2;
                break;
            case 'right':
                x = targetRect.right + spacing;
                y = targetRect.top + (targetRect.height - tooltipRect.height) / 2;
                break;
        }

        // Keep within viewport
        x = Math.max(spacing, Math.min(x, window.innerWidth - tooltipRect.width - spacing));
        y = Math.max(spacing, Math.min(y, window.innerHeight - tooltipRect.height - spacing));

        return { x, y };
    }

    scheduleHide() {
        this.hideTimeout = setTimeout(() => this.hide(), this.hideDelay);
    }

    hide() {
        if (this.currentTooltip) {
            this.currentTooltip.remove();
            this.currentTooltip = null;
        }
        clearTimeout(this.hideTimeout);
    }
}

// ============================================
// Retry Manager for Failed Operations
// ============================================
class RetryManager {
    constructor() {
        this.defaultOptions = {
            maxAttempts: 3,
            delay: 1000,
            backoff: 2,
            onRetry: null
        };
    }

    /**
     * Execute an async function with retry logic
     * @param {Function} fn - Async function to execute
     * @param {Object} options - Retry options
     * @returns {Promise} - Result of the function
     */
    async execute(fn, options = {}) {
        const opts = { ...this.defaultOptions, ...options };
        let lastError;
        let delay = opts.delay;

        for (let attempt = 1; attempt <= opts.maxAttempts; attempt++) {
            try {
                return await fn();
            } catch (error) {
                lastError = error;

                if (attempt === opts.maxAttempts) {
                    throw error;
                }

                if (opts.onRetry) {
                    opts.onRetry(attempt, error);
                }

                await this.sleep(delay);
                delay *= opts.backoff;
            }
        }

        throw lastError;
    }

    sleep(ms) {
        return new Promise(resolve => setTimeout(resolve, ms));
    }
}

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
            item.setAttribute('aria-selected', 'false');
            item.setAttribute('tabindex', '-1');
            if (item.dataset.view === viewName) {
                item.classList.add('active');
                item.setAttribute('aria-selected', 'true');
                item.setAttribute('tabindex', '0');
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

        // Update page title dynamically with i18n
        const titleKeys = {
            'dashboard': 'nav.dashboard',
            'projects': 'nav.projects',
            'workspace': 'nav.workspace',
            'git': 'nav.git',
            'orchestrator': 'nav.orchestrator',
            'agents': 'nav.agents',
            'roles': 'nav.roles',
            'boss-chat': 'nav.bossChat',
            'updates': 'nav.updates',
            'settings': 'nav.settings',
        };
        const titleText = (window.I18n && titleKeys[viewName]) 
            ? I18n.t(titleKeys[viewName]) 
            : (viewName.charAt(0).toUpperCase() + viewName.slice(1));
        const appTitle = (window.I18n && I18n.t('app.title')) ? I18n.t('app.title') : 'Code-Coder WebUI';
        document.title = `${titleText} - ${appTitle}`;
    }

    navigate(viewName) {
        window.location.hash = viewName;
    }

    updateBreadcrumb(viewName) {
        const breadcrumb = document.getElementById('breadcrumb');
        const keyMap = {
            'dashboard': 'nav.dashboard',
            'projects': 'nav.projects',
            'workspace': 'nav.workspace',
            'git': 'nav.git',
            'orchestrator': 'nav.orchestrator',
            'boss-chat': 'nav.bossChat',
            'updates': 'nav.updates',
            'settings': 'nav.settings',
        };
        const label = (window.I18n && keyMap[viewName])
            ? I18n.t(keyMap[viewName])
            : (viewName.charAt(0).toUpperCase() + viewName.slice(1));
        breadcrumb.innerHTML = `<span>${label}</span>`;
    }

    // ============================================
    // View Loaders
    // ============================================
    
    async loadDashboard() {
        try {
            const [projectsResp, agentsResp, gitStatus] = await Promise.all([
                AppState.api.getProjects().catch(() => null),
                AppState.api.getAgents().catch(() => null),
                AppState.api.getGitStatus().catch(() => null),
            ]);

            const projects = projectsResp?.data?.projects || (Array.isArray(projectsResp) ? projectsResp : []);
            const agentsList = agentsResp?.data?.agents ? Object.values(agentsResp.data.agents) : (Array.isArray(agentsResp) ? agentsResp : []);

            // Remove skeleton states and update with real data
            document.getElementById('stat-projects').textContent = projects.length || 0;
            document.getElementById('stat-agents').textContent =
                agentsList.filter(a => a.status?.ready === true).length || 0;
            document.getElementById('stat-tasks').textContent = '-';
            document.getElementById('stat-git').textContent = 
                gitStatus?.modified?.length || 0;

            // Load recent activity
            this.loadRecentActivity();
        } catch (error) {
            console.error('Failed to load dashboard:', error);
            Toasts.error('Failed to load dashboard data. Click to retry.', {
                onClose: () => this.loadDashboard()
            });
        }
    }

    async loadRecentActivity() {
        const activityList = document.getElementById('activity-list');
        activityList.innerHTML = `
            <div class="empty-state small">
                <i class="fas fa-info-circle" aria-hidden="true"></i>
                <p>No recent activity</p>
                <span class="empty-hint">Activity will appear here as you work</span>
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

    async loadGit() {
        // Delegate to GitManager if available
        if (typeof Git !== 'undefined' && Git) {
            await Git.refresh();
        }
    }

    async loadOrchestrator() {
        // Show loading state briefly then empty state
        const container = document.querySelector('.orchestrator-container');
        if (container) {
            // Content is already in HTML, just ensure proper state
            const status = document.getElementById('orch-status');
            if (status && status.textContent === t('orchestrator.idle', 'Idle')) {
                // Show empty state for logs
                const logContainer = document.getElementById('orch-log-container');
                if (logContainer && logContainer.children.length === 0) {
                    logContainer.innerHTML = `
                        <div class="orch-log-empty">
                            <i class="fas fa-terminal" aria-hidden="true"></i>
                            <p>${t('orchestrator.startRunToSeeLogs', 'Start a run to see logs here')}</p>
                            <span class="empty-hint">${t('orchestrator.startRunHint', 'Click the Start button to begin a workflow run')}</span>
                        </div>
                    `;
                }
            }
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
        if (!this._settingsBound) {
            // Note: Language button handlers are now set in UIHandlers.init()
            
            document.querySelectorAll('.settings-section input, .settings-section select').forEach(el => {
                el.addEventListener('change', () => this._saveSettingsToStorage());
            });
            document.getElementById('setting-default-project')?.addEventListener('change', async (event) => {
                const projectId = event.target.value || '';
                if (!projectId || !AppState.projectsView) {
                    return;
                }
                try {
                    await AppState.projectsView.switchProject(projectId);
                } catch (error) {
                    Notifications?.error(error.message || 'Failed to switch project');
                }
            });
            document.addEventListener('projectChanged', (event) => {
                this._populateDefaultProjectSetting(event.detail?.projectId || '');
            });
            document.addEventListener('projectsChanged', () => {
                this._populateDefaultProjectSetting();
            });

            this._settingsBound = true;
        }

        // Apply active state for current locale
        if (window.I18n) {
            I18n.setLocale(I18n.locale);
        }

        // Load saved settings from localStorage
        const saved = this._loadSettingsFromStorage();
        this._applySettingsToUI(saved);
        this._populateDefaultProjectSetting(saved.defaultProject || '');

        this._initControlCenterSettings();
    }

    _initControlCenterSettings() {
        if (!this._ccSettingsBound) {
            document.getElementById('cc-provider-id')?.addEventListener('change', () => this._updateControlCenterProviderUI());
            document.getElementById('cc-refresh-status')?.addEventListener('click', () => this._loadControlCenterStatus());
            document.getElementById('cc-reset-all')?.addEventListener('click', async () => this._resetControlCenter());
            document.getElementById('cc-sync-config')?.addEventListener('click', async () => {
                try {
                    await AppState.api.syncControlCenter();
                    Toasts?.success(t('app.controlCenter.synced', 'Control Center synced to runtime config'));
                    await Promise.allSettled([
                        this._loadControlCenterStatus(),
                        AppState.agentsView?.loadAgents?.(),
                        AppState.rolesView?.loadRoles?.(),
                    ]);
                } catch (error) {
                    Toasts?.error(error.message || t('app.controlCenter.failedSync', 'Failed to sync Control Center'));
                }
            });
            document.getElementById('cc-setup-form')?.addEventListener('submit', async (event) => {
                event.preventDefault();
                await this._submitControlCenterSetup();
            });
            document.getElementById('cc-start-oauth')?.addEventListener('click', async () => this._startControlCenterOAuth());
            document.getElementById('cc-verify-oauth')?.addEventListener('click', async () => this._verifyControlCenterOAuth());
            document.getElementById('cc-cancel-oauth')?.addEventListener('click', async () => this._cancelControlCenterOAuth());
            document.getElementById('cc-send-oauth-input')?.addEventListener('click', async () => this._sendControlCenterOAuthInput());
            document.getElementById('cc-oauth-input')?.addEventListener('keypress', async (event) => {
                if (event.key === 'Enter') {
                    event.preventDefault();
                    await this._sendControlCenterOAuthInput();
                }
            });
            document.getElementById('cc-submit-oauth-token')?.addEventListener('click', async () => this._submitOAuthToken());
            document.getElementById('cc-oauth-token')?.addEventListener('keypress', async (event) => {
                if (event.key === 'Enter') {
                    event.preventDefault();
                    await this._submitOAuthToken();
                }
            });
            document.getElementById('cc-status-details')?.addEventListener('click', async (event) => {
                const button = event.target.closest?.('[data-cc-action]');
                if (!button) return;
                event.preventDefault();
                await this._handleControlCenterEntityAction(button);
            });
            this._ccSettingsBound = true;
        }
        this._loadControlCenterStatus();
    }

    _selectedControlCenterProvider() {
        const providerId = document.getElementById('cc-provider-id')?.value || '';
        const providers = this._ccCatalogProviders || [];
        return providers.find(provider => provider.id === providerId) || null;
    }

    _updateControlCenterProviderUI() {
        const provider = this._selectedControlCenterProvider();
        const apiKeyInput = document.getElementById('cc-api-key');
        const startButton = document.getElementById('cc-start-oauth');
        const verifyButton = document.getElementById('cc-verify-oauth');
        const sendButton = document.getElementById('cc-send-oauth-input');
        const oauthInput = document.getElementById('cc-oauth-input');
        const hint = document.getElementById('cc-oauth-hint');
        const authTypes = provider?.auth_types || [];
        const supportsOAuth = authTypes.includes('oauth') || authTypes.includes('device_auth');
        const supportsApiKey = authTypes.includes('api_key');
        const ui = this._ccOauthUiState || {};
        const supportsManualInput = provider?.id === 'anthropic' || provider?.id === 'gemini' || Boolean(ui.input_required);

        if (apiKeyInput) {
            apiKeyInput.disabled = !supportsApiKey;
            apiKeyInput.placeholder = supportsApiKey
                ? t('settings.controlCenter.apiKeyPlaceholder', 'Optional secret')
                : t('app.controlCenter.oauthOnlyProvider', 'This provider uses OAuth / device auth');
        }
        if (startButton) startButton.disabled = !supportsOAuth;
        if (verifyButton) verifyButton.disabled = !supportsOAuth || !this._ccOauthSessionId;
        if (sendButton) sendButton.disabled = !supportsOAuth || !this._ccOauthSessionId || !supportsManualInput;
        if (oauthInput) {
            oauthInput.disabled = !supportsOAuth || !this._ccOauthSessionId || !supportsManualInput;
            oauthInput.placeholder = supportsManualInput
                ? (ui.input_placeholder || (provider?.id === 'anthropic' ? '/login' : provider?.id === 'gemini' ? 'Type 1 / 2 / 3 or paste code' : ''))
                : t('app.controlCenter.noManualInputNeeded', 'No manual terminal input required for this provider');
        }
        if (hint) {
            if (!supportsOAuth) {
                hint.textContent = t('app.controlCenter.noOauthDeviceAuth', 'This provider does not use OAuth/device auth.');
            } else if (!this._ccOauthSessionId) {
                hint.textContent = provider?.id === 'anthropic'
                    ? t('app.controlCenter.claudeLoginHint', 'Start the session, then send /login once Claude is ready.')
                    : provider?.id === 'gemini'
                        ? t('app.controlCenter.geminiLoginHint', 'Start the session, complete the Gemini/Google login flow if a browser opens, then click Verify Login.')
                        : t('app.controlCenter.startOauthHint', 'Start the session to begin device/OAuth login.');
            }
        }
    }

    _renderControlCenterOAuthSession(session) {
        const output = document.getElementById('cc-oauth-output');
        const hint = document.getElementById('cc-oauth-hint');
        const structured = document.getElementById('cc-oauth-structured');
        const tokenSection = document.getElementById('cc-oauth-token-section');
        const providerId = session?.provider_id || this._selectedControlCenterProvider()?.id || null;
        const prevSessionId = this._ccOauthSessionId;
        this._ccOauthSessionId = session?.id || null;
        this._ccOauthVerified = Boolean(session?.verified);
        this._ccOauthProviderId = session?.provider_id || null;
        this._ccOauthUiState = session?.ui || null;
        if (this._ccOauthSessionId !== prevSessionId) {
            this._ccOauthWasRunning = true; // reset transition tracking for new session
        }
        
        // Show/hide token input section based on backend state
        // For Anthropic/Claude, always show token field during OAuth (not for API key auth)
        if (tokenSection) {
            const isAnthropicOAuth = providerId === 'anthropic' && session?.running && !session?.verified;
            const hasOAuthUrl = Boolean(session?.ui?.browser_url);
            const showTokenSection = (isAnthropicOAuth && hasOAuthUrl) || (session?.ui?.input_required && session?.running && !session?.verified);
            tokenSection.style.display = showTokenSection ? 'block' : 'none';
            // Update label if provided by backend
            const label = tokenSection.querySelector('label');
            if (label && session?.ui?.input_label) {
                label.textContent = session.ui.input_label;
            }
            const input = tokenSection.querySelector('input');
            if (input && session?.ui?.input_placeholder) {
                input.placeholder = session.ui.input_placeholder;
            }
            // When callback relay is available, update label and placeholder
            if (providerId === 'anthropic' && session?.ui?.callback_port) {
                const tokenLabel = tokenSection.querySelector('label');
                if (tokenLabel) tokenLabel.textContent = 'Browser URL or Auth Code';
                const tokenInput = tokenSection.querySelector('input');
                if (tokenInput) tokenInput.placeholder = 'Paste the URL from your browser after login (connection refused page)';
            }
        }
        
        if (structured) {
            structured.innerHTML = this._renderControlCenterOAuthUi(session?.ui, providerId);
            structured.querySelectorAll('[data-cc-oauth-choice]').forEach(button => {
                button.addEventListener('click', async () => {
                    const value = button.dataset.ccOauthChoice;
                    if (!value) return;
                    const input = document.getElementById('cc-oauth-input');
                    if (input) input.value = value;
                    await this._sendControlCenterOAuthInput();
                });
            });
        }
        if (output) {
            if (session?.output) {
                output.textContent = session.output;
                output.classList.toggle('is-secondary', Boolean(session?.ui && (session.ui.browser_url || (session.ui.choices || []).length)));
            } else if (providerId === 'gemini' && session?.running) {
                output.textContent = t(
                    'app.controlCenter.geminiOutputSuppressed',
                    'Gemini uses an interactive terminal UI that is not rendered in this WebUI panel. Keep the session running, complete login if Gemini opens a browser flow, then click Verify Login.'
                );
                output.classList.add('is-secondary');
            } else {
                output.textContent = '';
                output.classList.remove('is-secondary');
            }
            output.scrollTop = output.scrollHeight;
        }
        if (hint) {
            const detail = session?.verification_detail ? ` | ${session.verification_detail}` : '';
            hint.textContent = session
                ? `${session.command_display}${session.verified ? ' | verified' : session.running ? ' | running' : ' | finished'}${detail}`
                : t('settings.controlCenter.noOauthSession', 'No OAuth session started.');
        }
        this._updateControlCenterProviderUI();
    }

    _renderControlCenterOAuthUi(ui, providerId) {
        if (!ui) return '';

        const cards = [];
        if (ui.prompt) {
            cards.push(`
                <div class="cc-oauth-card">
                    <strong>${this.escapeHtml(t('app.controlCenter.oauthPrompt', 'Current step'))}</strong>
                    <div>${this.escapeHtml(ui.prompt)}</div>
                </div>
            `);
        }
        if (ui.browser_url) {
            cards.push(`
                <div class="cc-oauth-card">
                    <strong>${this.escapeHtml(t('app.controlCenter.browserUrl', 'Browser URL'))}</strong>
                    <a class="cc-oauth-link" href="${this.escapeHtml(ui.browser_url)}" target="_blank" rel="noopener noreferrer">${this.escapeHtml(ui.browser_url)}</a>
                </div>
            `);
        }
        if (ui.user_code) {
            cards.push(`
                <div class="cc-oauth-card">
                    <strong>${this.escapeHtml(t('app.controlCenter.oneTimeCode', 'One-time code'))}</strong>
                    <span class="cc-oauth-code">${this.escapeHtml(ui.user_code)}</span>
                </div>
            `);
        }
        if (Array.isArray(ui.choices) && ui.choices.length) {
            cards.push(`
                <div class="cc-oauth-card">
                    <strong>${this.escapeHtml(t('app.controlCenter.availableChoices', 'Available choices'))}</strong>
                    <div class="cc-oauth-choices">
                        ${ui.choices.map(choice => `
                            <button class="btn btn-secondary btn-sm" type="button" data-cc-oauth-choice="${this.escapeHtml(choice.value)}">
                                ${this.escapeHtml(choice.value)}. ${this.escapeHtml(choice.label)}
                            </button>
                        `).join('')}
                    </div>
                </div>
            `);
        }
        if (Array.isArray(ui.instructions) && ui.instructions.length) {
            cards.push(`
                <div class="cc-oauth-card">
                    <strong>${this.escapeHtml(t('app.controlCenter.loginInstructions', 'Instructions'))}</strong>
                    ${ui.instructions.map(text => `<div>${this.escapeHtml(text)}</div>`).join('')}
                </div>
            `);
        }
        if (!cards.length && providerId === 'gemini') {
            cards.push(`
                <div class="cc-oauth-card">
                    <strong>${this.escapeHtml(t('app.controlCenter.loginInstructions', 'Instructions'))}</strong>
                    <div>${this.escapeHtml(t('app.controlCenter.geminiOutputSuppressed', 'Gemini uses an interactive terminal UI that is not rendered in this WebUI panel. Keep the session running, complete login if Gemini opens a browser flow, then click Verify Login.'))}</div>
                </div>
            `);
        }
        return cards.join('');
    }

    async _pollControlCenterOAuthSession() {
        if (!this._ccOauthSessionId) return;
        try {
            const response = await AppState.api.getControlCenterOAuthSession(this._ccOauthSessionId);
            const wasRunning = this._ccOauthWasRunning ?? true;
            const isRunning = Boolean(response.data?.running);
            this._ccOauthWasRunning = isRunning;
            this._renderControlCenterOAuthSession(response.data);
            if (isRunning) {
                this._ccOauthPollTimer = window.setTimeout(() => this._pollControlCenterOAuthSession(), 1500);
            } else if (wasRunning && !isRunning && !response.data?.verified) {
                // Session just exited — trigger one more verify attempt
                await new Promise(resolve => setTimeout(resolve, 1500));
                await this._verifyControlCenterOAuth();
            }
        } catch (error) {
            if (error?.status === 404 || /OAuth session not found/i.test(String(error?.message || ''))) {
                this._renderControlCenterOAuthSession(null);
                return;
            }
            this._renderControlCenterOAuthSession(null);
            Toasts?.error(error.message || t('app.controlCenter.oauthSessionLost', 'OAuth session lost'));
        }
    }

    async _startControlCenterOAuth() {
        const provider = this._selectedControlCenterProvider();
        if (!provider) {
            Toasts?.warning(t('app.controlCenter.chooseProviderFirst', 'Choose a provider first'));
            return;
        }
        try {
            if (this._ccOauthPollTimer) {
                window.clearTimeout(this._ccOauthPollTimer);
            }
            const response = await AppState.api.startControlCenterOAuth(provider.id);
            this._renderControlCenterOAuthSession(response.data);
            this._pollControlCenterOAuthSession();
        } catch (error) {
            Toasts?.error(error.message || t('app.controlCenter.failedStartOauth', 'Failed to start OAuth login'));
        }
    }

    async _sendControlCenterOAuthInput() {
        if (!this._ccOauthSessionId) {
            Toasts?.warning(t('app.controlCenter.startOauthFirst', 'Start an OAuth session first'));
            return;
        }
        const input = document.getElementById('cc-oauth-input');
        const text = input?.value || '';
        if (!text) return;
        try {
            const response = await AppState.api.sendControlCenterOAuthInput(this._ccOauthSessionId, `${text}\n`);
            this._renderControlCenterOAuthSession(response.data);
            input.value = '';
        } catch (error) {
            Toasts?.error(error.message || t('app.controlCenter.failedSendOauthInput', 'Failed to send OAuth input'));
        }
    }

    async _verifyControlCenterOAuth() {
        if (!this._ccOauthSessionId) {
            Toasts?.warning(t('app.controlCenter.startOauthFirst', 'Start an OAuth session first'));
            return;
        }
        try {
            const response = await AppState.api.verifyControlCenterOAuth(this._ccOauthSessionId);
            this._renderControlCenterOAuthSession(response.data);
            if (response.data?.verified) {
                Toasts?.success(t('app.controlCenter.oauthVerified', 'OAuth login verified'));
            } else {
                Toasts?.warning(t('app.controlCenter.oauthNotVerified', 'OAuth login probe did not verify the session'));
            }
        } catch (error) {
            Toasts?.error(error.message || t('app.controlCenter.oauthVerificationFailed', 'OAuth verification failed'));
        }
    }

    async _cancelControlCenterOAuth() {
        if (!this._ccOauthSessionId) return;
        try {
            await AppState.api.cancelControlCenterOAuth(this._ccOauthSessionId);
        } catch (error) {
            if (!(error?.status === 404 || /OAuth session not found/i.test(String(error?.message || '')))) {
                Toasts?.error(error.message || t('app.controlCenter.failedStopOauth', 'Failed to stop OAuth session'));
            }
        } finally {
            if (this._ccOauthPollTimer) {
                window.clearTimeout(this._ccOauthPollTimer);
                this._ccOauthPollTimer = null;
            }
            this._renderControlCenterOAuthSession(null);
        }
    }

    async _submitOAuthToken() {
        const tokenInput = document.getElementById('cc-oauth-token');
        const token = tokenInput?.value?.trim();
        if (!token) {
            Toasts?.warning(t('settings.controlCenter.enterToken', 'Please enter your one-time token'));
            return;
        }
        if (token.length < 4) {
            Toasts?.warning(t('settings.controlCenter.invalidToken', 'Token seems too short. Please check and try again.'));
            return;
        }
        const submitBtn = document.getElementById('cc-submit-oauth-token');
        if (submitBtn) {
            submitBtn.disabled = true;
            submitBtn.innerHTML = `<i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> ${t('settings.controlCenter.submitting', 'Submitting...')}`;
        }
        try {
            const response = await AppState.api.submitControlCenterOAuthToken(this._ccOauthSessionId, token);
            if (response?.success) {
                Toasts?.success(t('settings.controlCenter.tokenSubmitted', 'Token submitted successfully'));
                tokenInput.value = '';
                // Staggered auto-verify: T+3s, T+8s, T+15s, T+25s
                const retryDelays = [3000, 5000, 7000, 10000];
                for (const delay of retryDelays) {
                    await new Promise(resolve => setTimeout(resolve, delay));
                    if (this._ccOauthVerified) break;
                    await this._verifyControlCenterOAuth();
                    if (this._ccOauthVerified) break;
                }
            } else {
                throw new Error(response?.error || 'Token submission failed');
            }
        } catch (error) {
            Toasts?.error(error?.message || t('settings.controlCenter.tokenSubmitFailed', 'Failed to submit token'));
        } finally {
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.innerHTML = `<i class="fas fa-check" aria-hidden="true"></i> ${t('settings.controlCenter.submitToken', 'Submit Token')}`;
            }
        }
    }

    async _loadControlCenterStatus() {
        const summary = document.getElementById('cc-status-summary');
        const details = document.getElementById('cc-status-details');
        const providerSelect = document.getElementById('cc-provider-id');
        if (summary) {
            summary.innerHTML = `
                <i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i>
                <p>${this.escapeHtml(t('settings.controlCenter.loadingStatus', 'Loading Control Center status...'))}</p>
            `;
        }
        if (details) {
            details.innerHTML = '';
        }
        try {
            const [statusResponse, catalogResponse] = await Promise.all([
                AppState.api.getControlCenterStatus(),
                AppState.api.getControlCenterCatalog(),
            ]);
            const data = statusResponse.data || {};
            const catalog = catalogResponse.data || {};
            this._ccCatalogProviders = Array.isArray(catalog.providers) ? catalog.providers : [];
            if (providerSelect && Array.isArray(catalog.providers)) {
                const currentValue = providerSelect.value;
                providerSelect.innerHTML = catalog.providers.map(provider => (
                    `<option value="${this.escapeHtml(provider.id)}">${this.escapeHtml(provider.display_name || provider.id)}</option>`
                )).join('');
                if (currentValue && catalog.providers.some(provider => provider.id === currentValue)) {
                    providerSelect.value = currentValue;
                }
            }
            this._updateControlCenterProviderUI();
            if (summary) {
                const restrictions = data.restrictions || {};
                const providersDetail = Array.isArray(data.providers_detail) ? data.providers_detail : [];
                const subscriptionsDetail = Array.isArray(data.subscriptions_detail) ? data.subscriptions_detail : [];
                const agentsDetail = Array.isArray(data.agents_detail) ? data.agents_detail : [];
                const providers = providersDetail.length || Number(data.providers || 0);
                const subscriptions = subscriptionsDetail.length || Number(data.subscriptions || 0);
                const agents = agentsDetail.length || Number(data.agents || 0);
                const systemMode = String(data.system_mode || 'UNKNOWN').toUpperCase();
                const modeLabelMap = {
                    READY: t('app.controlCenter.modeReady', 'Ready'),
                    DEGRADED: t('app.controlCenter.modeDegraded', 'Degraded'),
                    BLOCKED: t('app.controlCenter.modeBlocked', 'Blocked'),
                    UNKNOWN: t('app.controlCenter.modeUnknown', 'Unknown'),
                };
                const modeClass = systemMode === 'READY'
                    ? 'ready'
                    : systemMode === 'DEGRADED'
                        ? 'degraded'
                        : 'blocked';
                summary.innerHTML = `
                    <div class="cc-summary-hero">
                        <div class="cc-summary-topline">
                            <div>
                                <div class="cc-mode-badge ${modeClass}">${this.escapeHtml(modeLabelMap[systemMode] || systemMode)}</div>
                                <div class="cc-summary-note">${this.escapeHtml(restrictions.description || '')}</div>
                            </div>
                            <div class="cc-summary-note">
                                ${this.escapeHtml(t('app.controlCenter.executionAllowed', 'Execution allowed'))}: <strong>${this.escapeHtml(restrictions.agent_execution ? t('app.controlCenter.yes', 'Yes') : t('app.controlCenter.no', 'No'))}</strong><br>
                                ${this.escapeHtml(t('app.controlCenter.initialized', 'Initialized'))}: <strong>${this.escapeHtml(data.initialized ? t('app.controlCenter.yes', 'Yes') : t('app.controlCenter.no', 'No'))}</strong>
                            </div>
                        </div>
                        <div class="cc-stats-grid">
                            <div class="cc-stat-tile">
                                <div class="cc-stat-value">${providers}</div>
                                <div class="cc-stat-label">${this.escapeHtml(t('app.controlCenter.providers', 'Providers'))}</div>
                            </div>
                            <div class="cc-stat-tile">
                                <div class="cc-stat-value">${subscriptions}</div>
                                <div class="cc-stat-label">${this.escapeHtml(t('app.controlCenter.subscriptions', 'Subscriptions'))}</div>
                            </div>
                            <div class="cc-stat-tile">
                                <div class="cc-stat-value">${agents}</div>
                                <div class="cc-stat-label">${this.escapeHtml(t('app.controlCenter.agents', 'Agents'))}</div>
                            </div>
                            <div class="cc-stat-tile">
                                <div class="cc-stat-value">${this.escapeHtml(restrictions.agent_execution ? t('app.controlCenter.on', 'On') : t('app.controlCenter.off', 'Off'))}</div>
                                <div class="cc-stat-label">${this.escapeHtml(t('app.controlCenter.execution', 'Execution'))}</div>
                            </div>
                        </div>
                    </div>
                `;
            }
            if (details) {
                const providersDetail = Array.isArray(data.providers_detail) ? data.providers_detail : [];
                const subscriptionsDetail = Array.isArray(data.subscriptions_detail) ? data.subscriptions_detail : [];
                const agentsDetail = Array.isArray(data.agents_detail) ? data.agents_detail : [];
                details.innerHTML = `
                    ${this._renderControlCenterEntitySection(t('app.controlCenter.configuredProviders', 'Configured Providers'), providersDetail, (provider) => `
                        <div class="detail-row">
                            <span class="detail-label">${this.escapeHtml(provider.display_name || provider.name || provider.id || 'provider')}</span>
                            <div class="detail-value">
                                <div class="cc-row-main">${this.escapeHtml(provider.id || '')} · ${this.escapeHtml((provider.auth_types || []).join(', ') || t('app.controlCenter.unknownAuth', 'unknown auth'))}</div>
                                <div class="cc-row-actions">
                                    <button class="btn btn-danger btn-sm" type="button" data-cc-action="delete-provider" data-provider-id="${this.escapeHtml(provider.id || '')}" data-provider-name="${this.escapeHtml(provider.display_name || provider.id || 'provider')}">${this.escapeHtml(t('common.delete', 'Delete'))}</button>
                                </div>
                            </div>
                        </div>
                    `)}
                    ${this._renderControlCenterEntitySection(t('app.controlCenter.configuredSubscriptions', 'Configured Subscriptions'), subscriptionsDetail, (subscription) => `
                        <div class="detail-row">
                            <span class="detail-label">${this.escapeHtml(subscription.name || 'subscription')}</span>
                            <div class="detail-value">
                                <div class="cc-row-main">${this.escapeHtml(subscription.provider_id || t('app.controlCenter.unknownProvider', 'unknown provider'))} · ${this.escapeHtml(subscription.access_type || t('app.controlCenter.unknownAccess', 'unknown access'))} · ${this.escapeHtml(subscription.validation_status || subscription.state || t('common.unknown', 'Unknown'))}</div>
                                <div class="cc-row-actions">
                                    <button class="btn btn-danger btn-sm" type="button" data-cc-action="delete-subscription" data-subscription-id="${this.escapeHtml(subscription.id || '')}" data-subscription-name="${this.escapeHtml(subscription.name || 'subscription')}">${this.escapeHtml(t('common.delete', 'Delete'))}</button>
                                </div>
                            </div>
                        </div>
                    `)}
                    ${this._renderControlCenterEntitySection(t('app.controlCenter.configuredAgents', 'Configured Agents'), agentsDetail, (agent) => `
                        <div class="detail-row">
                            <span class="detail-label">${this.escapeHtml(agent.name || 'agent')}</span>
                            <div class="detail-value">
                                <div class="cc-row-main">${this.escapeHtml(agent.role || t('app.controlCenter.unknownRole', 'unknown role'))} · ${this.escapeHtml(agent.preferred_provider_id || t('app.controlCenter.unknownProvider', 'unknown provider'))} · ${this.escapeHtml(agent.state || t('app.controlCenter.unknownState', 'unknown state'))}${agent.model ? ` · ${this.escapeHtml(this._redactControlCenterValue(agent.model))}` : ''}</div>
                                <div class="cc-row-actions">
                                    <button class="btn btn-danger btn-sm" type="button" data-cc-action="delete-agent" data-agent-id="${this.escapeHtml(agent.id || '')}" data-agent-name="${this.escapeHtml(agent.name || 'agent')}">${this.escapeHtml(t('common.delete', 'Delete'))}</button>
                                </div>
                            </div>
                        </div>
                    `)}
                `;
            }
        } catch (error) {
            if (summary) {
                summary.innerHTML = `
                    <i class="fas fa-exclamation-circle" aria-hidden="true"></i>
                    <p>${this.escapeHtml(error.message || t('app.controlCenter.failedLoadStatus', 'Failed to load Control Center status'))}</p>
                `;
            }
            if (details) {
                details.innerHTML = '';
            }
        }
    }

    _renderControlCenterEntitySection(title, items, rowRenderer) {
        const safeItems = Array.isArray(items) ? items : [];
        return `
            <div class="cc-entity-card">
                <div class="cc-entity-header">
                    <h4>${this.escapeHtml(title)}</h4>
                    <span class="cc-entity-count">${this.escapeHtml(safeItems.length === 1 ? t('app.controlCenter.oneItem', '1 item') : t('app.controlCenter.items', '{n} items', { n: safeItems.length }))}</span>
                </div>
                <div>
                    ${safeItems.length ? `
                    <div class="detail-table">
                        ${safeItems.map(item => rowRenderer(item)).join('')}
                    </div>
                    ` : `
                    <div class="empty-state" style="padding:var(--sp-md);">
                        <i class="fas fa-inbox" aria-hidden="true"></i>
                        <p>${this.escapeHtml(t('app.controlCenter.noEntriesYet', 'No entries yet.'))}</p>
                    </div>
                    `}
                </div>
            </div>
        `;
    }

    _redactControlCenterValue(value) {
        const text = String(value || '').trim();
        if (!text) return '';
        if (text.length > 24 || /^sk[-_]/i.test(text) || /[A-Za-z0-9_\-]{20,}/.test(text)) {
            return `${text.slice(0, 4)}...${text.slice(-4)}`;
        }
        return text;
    }

    async _handleControlCenterEntityAction(button) {
        const action = button.dataset.ccAction || '';
        if (action === 'delete-agent') {
            await this._deleteControlCenterAgent(button.dataset.agentId, button.dataset.agentName);
            return;
        }
        if (action === 'delete-subscription') {
            await this._deleteControlCenterSubscription(button.dataset.subscriptionId, button.dataset.subscriptionName);
            return;
        }
        if (action === 'delete-provider') {
            await this._deleteControlCenterProvider(button.dataset.providerId, button.dataset.providerName);
        }
    }

    async _deleteControlCenterAgent(agentId, agentName) {
        if (!agentId) return;
        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm(`Remove Control Center agent '${agentName || agentId}'?`, {
                title: t('app.controlCenter.deleteAgentTitle', 'Delete Agent'),
                confirmText: t('app.controlCenter.deleteAgentTitle', 'Delete Agent'),
                type: 'danger',
            })
            : confirm(`Remove Control Center agent '${agentName || agentId}'?`);
        if (!confirmed) return;
        await AppState.api.deleteControlCenterAgent(agentId);
        Toasts?.success(t('app.controlCenter.removedAgent', "Removed agent '{name}'", { name: agentName || agentId }));
        await Promise.allSettled([
            this._loadControlCenterStatus(),
            AppState.agentsView?.loadAgents?.(),
            AppState.rolesView?.loadRoles?.(),
        ]);
    }

    async _deleteControlCenterSubscription(subscriptionId, subscriptionName) {
        if (!subscriptionId) return;
        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm(`Delete subscription '${subscriptionName || subscriptionId}' and dependent agents?`, {
                title: t('app.controlCenter.deleteSubscriptionTitle', 'Delete Subscription'),
                confirmText: t('app.controlCenter.deleteSubscriptionTitle', 'Delete Subscription'),
                type: 'danger',
            })
            : confirm(`Delete subscription '${subscriptionName || subscriptionId}' and dependent agents?`);
        if (!confirmed) return;
        await AppState.api.deleteControlCenterSubscription(subscriptionId);
        Toasts?.success(t('app.controlCenter.removedSubscription', "Removed subscription '{name}'", { name: subscriptionName || subscriptionId }));
        await Promise.allSettled([
            this._loadControlCenterStatus(),
            AppState.agentsView?.loadAgents?.(),
            AppState.rolesView?.loadRoles?.(),
        ]);
    }

    async _deleteControlCenterProvider(providerId, providerName) {
        if (!providerId) return;
        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm(`Delete provider '${providerName || providerId}' and all dependent subscriptions and agents?`, {
                title: t('app.controlCenter.deleteProviderTitle', 'Delete Provider'),
                confirmText: t('app.controlCenter.deleteProviderTitle', 'Delete Provider'),
                type: 'danger',
            })
            : confirm(`Delete provider '${providerName || providerId}' and all dependent subscriptions and agents?`);
        if (!confirmed) return;
        await AppState.api.deleteControlCenterProvider(providerId);
        Toasts?.success(t('app.controlCenter.removedProvider', "Removed provider '{name}'", { name: providerName || providerId }));
        await Promise.allSettled([
            this._loadControlCenterStatus(),
            AppState.agentsView?.loadAgents?.(),
            AppState.rolesView?.loadRoles?.(),
        ]);
    }

    async _resetControlCenter() {
        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm('Reset the entire Control Center, including providers, subscriptions, agents and stored credentials?', {
                title: t('settings.controlCenter.reset', 'Reset Control Center'),
                confirmText: t('settings.controlCenter.reset', 'Reset Control Center'),
                type: 'danger',
            })
            : confirm('Reset the entire Control Center, including providers, subscriptions, agents and stored credentials?');
        if (!confirmed) return;
        await AppState.api.resetControlCenter();
        this._renderControlCenterOAuthSession(null);
        Toasts?.success(t('app.controlCenter.resetDone', 'Control Center has been reset'));
        await Promise.allSettled([
            this._loadControlCenterStatus(),
            AppState.agentsView?.loadAgents?.(),
            AppState.rolesView?.loadRoles?.(),
        ]);
    }

    async _submitControlCenterSetup() {
        const submitButton = document.getElementById('cc-run-setup');
        const payload = {
            provider_id: document.getElementById('cc-provider-id')?.value || '',
            subscription_name: document.getElementById('cc-subscription-name')?.value || 'default',
            agent_name: document.getElementById('cc-agent-name')?.value || 'main',
            agent_role: document.getElementById('cc-agent-role')?.value || 'coder',
            model: document.getElementById('cc-model')?.value || '',
            api_key: document.getElementById('cc-api-key')?.value || '',
            oauth_session_id: this._ccOauthVerified && this._ccOauthProviderId === (document.getElementById('cc-provider-id')?.value || '')
                ? this._ccOauthSessionId
                : '',
            strict: Boolean(document.getElementById('cc-strict-mode')?.checked),
        };

        try {
            if (submitButton) {
                submitButton.disabled = true;
                submitButton.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> <span>${this.escapeHtml(t('app.controlCenter.applying', 'Applying...'))}</span>`;
            }
            const response = await AppState.api.setupControlCenter(payload);
            const errors = response.data?.errors || [];
            const warnings = response.data?.warnings || [];
            if (response.success) {
                const msg = warnings.length
                    ? t('app.controlCenter.configuredWarning', 'Control Center configured (warning: {warning})', { warning: warnings[0] })
                    : t('app.controlCenter.configured', 'Control Center configured');
                Toasts?.success(msg);
                document.getElementById('cc-api-key').value = '';
            } else {
                Toasts?.error(errors[0] || response.message || t('app.controlCenter.setupFailed', 'Control Center setup failed'));
            }
            await Promise.allSettled([
                this._loadControlCenterStatus(),
                AppState.agentsView?.loadAgents?.(),
                AppState.rolesView?.loadRoles?.(),
            ]);
        } catch (error) {
            Toasts?.error(error.message || t('app.controlCenter.setupFailed', 'Control Center setup failed'));
        } finally {
            if (submitButton) {
                submitButton.disabled = false;
                submitButton.innerHTML = `<i class="fas fa-play"></i> <span>${this.escapeHtml(t('settings.controlCenter.applySetup', 'Apply Setup'))}</span>`;
            }
        }
    }

    _settingsFieldMap() {
        return [
            { id: 'setting-autosave',          key: 'autoSave',        type: 'bool',   def: true },
            { id: 'setting-autorefresh',        key: 'autoRefresh',     type: 'bool',   def: true },
            { id: 'setting-refresh-interval',   key: 'refreshInterval', type: 'int',    def: 30 },
            { id: 'setting-notifications',      key: 'notifications',   type: 'bool',   def: false },
            { id: 'setting-theme',              key: 'theme',           type: 'string', def: 'dark' },
            { id: 'setting-sidebar-collapsed',  key: 'sidebarCollapsed',type: 'bool',   def: false },
            { id: 'setting-animations',         key: 'animations',      type: 'bool',   def: true },
            { id: 'setting-compact',            key: 'compact',         type: 'bool',   def: false },
            { id: 'setting-api-url',            key: 'apiUrl',          type: 'string', def: '/api' },
            { id: 'setting-api-timeout',        key: 'apiTimeout',      type: 'int',    def: 30000 },
            { id: 'setting-max-agents',         key: 'maxAgents',       type: 'int',    def: 5 },
            { id: 'setting-agent-timeout',      key: 'agentTimeout',    type: 'int',    def: 300 },
            { id: 'setting-retry-on-error',     key: 'retryOnError',    type: 'bool',   def: true },
        ];
    }

    _loadSettingsFromStorage() {
        try {
            const raw = window.SafeStorage?.get('cc-settings');
            return raw ? JSON.parse(raw) : {};
        } catch { return {}; }
    }

    _applySettingsToUI(settings) {
        this._settingsFieldMap().forEach(({ id, key, type, def }) => {
            const el = document.getElementById(id);
            if (!el) return;
            const val = settings[key] !== undefined ? settings[key] : def;
            if (type === 'bool') {
                el.checked = Boolean(val);
            } else {
                el.value = val;
            }
        });
        this._applyRuntimeSettings(settings);
    }

    _saveSettingsToStorage() {
        const settings = {};
        this._settingsFieldMap().forEach(({ id, key, type }) => {
            const el = document.getElementById(id);
            if (!el) return;
            settings[key] = type === 'bool' ? el.checked
                          : type === 'int'  ? parseInt(el.value, 10)
                          : el.value;
        });
        const defaultProjectSelect = document.getElementById('setting-default-project');
        if (defaultProjectSelect) {
            settings.defaultProject = defaultProjectSelect.value || '';
        }
        try {
            window.SafeStorage?.set('cc-settings', JSON.stringify(settings));
            this._applyRuntimeSettings(settings);
            Toasts?.success(t('settings.settingsSaved', 'Settings saved successfully'), { duration: 1500 });
        } catch { /* ignore */ }
    }

    _populateDefaultProjectSetting(selectedProjectId = '') {
        const select = document.getElementById('setting-default-project');
        if (!select) return;

        const projects = AppState.projectsView?.projects || [];
        const activeProjectId = AppState.projectsView?.activeProjectId || '';
        const desiredProjectId = selectedProjectId || activeProjectId || '';
        const options = [
            `<option value="">${this.escapeHtml(t('common.none', 'None'))}</option>`,
            ...projects.map((project) => `
                <option value="${this.escapeHtml(project.id)}">${this.escapeHtml(project.name)}</option>
            `),
        ];
        select.innerHTML = options.join('');
        select.value = projects.some(project => project.id === desiredProjectId) ? desiredProjectId : '';
    }

    _applyRuntimeSettings(settings = {}) {
        const requestedTheme = settings.theme || 'dark';
        const prefersLight = window.matchMedia?.('(prefers-color-scheme: light)').matches;
        const effectiveTheme = requestedTheme === 'auto'
            ? (prefersLight ? 'light' : 'dark')
            : requestedTheme;

        document.documentElement.setAttribute('data-theme', effectiveTheme);
        document.documentElement.setAttribute('data-theme-mode', requestedTheme);
        if (settings.compact !== undefined) {
            document.body.classList.toggle('compact-mode', Boolean(settings.compact));
        }
        document.body.classList.toggle('sidebar-collapsed', Boolean(settings.sidebarCollapsed));
        document.body.classList.toggle('animations-disabled', settings.animations === false);

        if (this._themeMediaQuery && this._themeChangeHandler) {
            this._themeMediaQuery.removeEventListener?.('change', this._themeChangeHandler);
            this._themeMediaQuery.removeListener?.(this._themeChangeHandler);
            this._themeMediaQuery = null;
            this._themeChangeHandler = null;
        }

        if (requestedTheme === 'auto' && window.matchMedia) {
            this._themeMediaQuery = window.matchMedia('(prefers-color-scheme: light)');
            this._themeChangeHandler = (event) => {
                document.documentElement.setAttribute('data-theme', event.matches ? 'light' : 'dark');
            };
            this._themeMediaQuery.addEventListener?.('change', this._themeChangeHandler);
            this._themeMediaQuery.addListener?.(this._themeChangeHandler);
        }

        const apiBaseUrl = settings.apiUrl || '/api';
        const parsedTimeout = Number.isFinite(settings.apiTimeout)
            ? settings.apiTimeout
            : parseInt(settings.apiTimeout, 10);
        window.SafeStorage?.set('api-base-url', apiBaseUrl);
        if (window.AppState?.api) {
            AppState.api.setBaseUrl(apiBaseUrl);
            AppState.api.setTimeout(parsedTimeout);
        }

        if (settings.notifications && typeof Notification !== 'undefined' && Notification.permission === 'default') {
            Notification.requestPermission().catch(() => {});
        }

        AppState.dashboardView?.startAutoRefresh?.();
        AppState.projectsView?.startAutoRefresh?.();
        AppState.agentsView?.startAutoRefresh?.();
        AppState.rolesView?.startAutoRefresh?.();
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
// Legacy Notification System (for compatibility)
// ============================================
class NotificationSystem {
    constructor() {
        this.container = document.getElementById('notification-container');
        this.notifications = [];
    }

    show(message, type = 'info', duration = 5000) {
        // Delegate to new toast system
        return Toasts.show(message, { type, duration });
    }

    success(message, duration) {
        return Toasts.success(message, { duration });
    }

    error(message, duration) {
        return Toasts.error(message, { duration });
    }

    warning(message, duration) {
        return Toasts.warning(message, { duration });
    }

    info(message, duration) {
        return Toasts.info(message, { duration });
    }

    dismiss(id) {
        Toasts.dismiss(id);
    }

    updateBadge() {
        const badge = document.getElementById('notification-badge');
        if (badge) {
            const count = Toasts.toasts.size;
            badge.textContent = count;
            badge.style.display = count > 0 ? 'block' : 'none';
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

        // Language button handlers (set early, before loadSettings is called)
        document.querySelectorAll('.lang-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (window.I18n) {
                    const result = I18n.setLocale(btn.dataset.lang);
                    if (result) {
                        Toasts?.success(`Language: ${btn.dataset.lang.toUpperCase()}`);
                    }
                }
            });
        });

        // Settings navigation
        document.querySelectorAll('.settings-nav-item').forEach(item => {
            item.addEventListener('click', (e) => {
                const target = e.currentTarget;
                const sectionId = target.dataset.settings;
                
                // Update nav
                document.querySelectorAll('.settings-nav-item').forEach(nav => {
                    nav.classList.remove('active');
                    nav.setAttribute('aria-selected', 'false');
                    nav.setAttribute('tabindex', '-1');
                });
                target.classList.add('active');
                target.setAttribute('aria-selected', 'true');
                target.setAttribute('tabindex', '0');
                
                // Update section
                document.querySelectorAll('.settings-section').forEach(section => {
                    section.classList.remove('active');
                    section.hidden = true;
                });
                const section = document.getElementById(`settings-${sectionId}`);
                if (!section) return;
                section.classList.add('active');
                section.hidden = false;
            });
        });

        // Dashboard tabs — scoped to dashboard view (DashboardView also handles this,
        // but we keep a lightweight fallback here scoped to #view-dashboard)
        const dashView = document.getElementById('view-dashboard');
        if (dashView) {
            dashView.querySelectorAll('.dashboard-tab').forEach(tab => {
                tab.addEventListener('click', (e) => {
                    const target = e.currentTarget;
                    const tabId = target.dataset.tab;
                    dashView.querySelectorAll('.dashboard-tab').forEach(t => {
                        t.classList.remove('active');
                        t.setAttribute('aria-selected', 'false');
                        t.setAttribute('tabindex', '-1');
                    });
                    target.classList.add('active');
                    target.setAttribute('aria-selected', 'true');
                    target.setAttribute('tabindex', '0');
                    dashView.querySelectorAll('.dashboard-panel').forEach(panel => {
                        panel.classList.remove('active');
                        panel.hidden = true;
                    });
                    const panel = dashView.querySelector(`.dashboard-panel[data-panel="${tabId}"]`);
                    if (panel) {
                        panel.classList.add('active');
                        panel.hidden = false;
                    }
                });
            });
        }

        // Chat input
        const chatInput = document.getElementById('boss-chat-input');
        const chatSend = document.getElementById('boss-chat-send');
        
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

        // Empty state add project button
        document.getElementById('btn-empty-add-project')?.addEventListener('click', () => {
            this.showNewProjectModal();
        });

        // Keyboard shortcuts modal
        document.getElementById('keyboard-shortcuts-btn')?.addEventListener('click', () => {
            document.getElementById('keyboard-shortcuts-modal').classList.add('active');
        });

        // Close modal buttons
        document.querySelectorAll('[data-close-modal]').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const modal = e.target.closest('.modal');
                if (modal) {
                    modal.classList.remove('active');
                }
            });
        });

        // Notifications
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
            <div class="notification-item ${n.read ? '' : 'unread'}" data-id="${n.id}" role="listitem">
                <div class="notification-item-icon ${n.type}">
                    <i class="fas fa-${icons[n.type] || 'info-circle'}" aria-hidden="true"></i>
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
        Toasts.info('Notifications cleared');
    }

    formatTime(date) {
        if (!date) return t('common.unknown', 'Unknown');
        const d = new Date(date);
        const now = new Date();
        const diff = now - d;
        
        if (diff < 60000) return t('common.justNow', 'Just now');
        if (diff < 3600000) return t('common.minutesAgo', '{n}m ago', { n: Math.floor(diff / 60000) });
        if (diff < 86400000) return t('common.hoursAgo', '{n}h ago', { n: Math.floor(diff / 3600000) });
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
        const loadingId = this.addChatMessage('<div class="loading-spinner small"></div> Thinking...', 'system');
        
        try {
            const response = await AppState.api.sendBossChat(message);
            
            // Remove loading and add response
            document.getElementById(`msg-${loadingId}`)?.remove();
            this.addChatMessage(response.message || response.content || 'No response', 'system');
        } catch (error) {
            document.getElementById(`msg-${loadingId}`)?.remove();
            this.addChatMessage('Sorry, I encountered an error. Please try again.', 'system');
            Toasts.error('Failed to send message');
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
            <div class="message-avatar" aria-hidden="true">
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
        this.retryManager = new RetryManager();
    }

    async checkConnection() {
        try {
            const healthy = await this.retryManager.execute(
                () => AppState.api.healthCheck(),
                { maxAttempts: 2, delay: 500 }
            );
            this.setStatus(healthy);
        } catch {
            this.setStatus(false);
        }
    }

    setStatus(connected) {
        const wasConnected = this.isConnected;
        this.isConnected = connected;
        const dot = this.statusElement.querySelector('.status-dot');
        const text = this.statusElement.querySelector('.status-text');
        
        if (connected) {
            dot.classList.remove('disconnected');
            text.textContent = window.I18n ? I18n.t('common.connected') : 'Connected';
            if (!wasConnected) {
                Toasts.success(window.I18n ? I18n.t('common.connected') : 'Connected');
            }
        } else {
            dot.classList.add('disconnected');
            text.textContent = window.I18n ? I18n.t('common.disconnected') : 'Disconnected';
            if (wasConnected) {
                Toasts.error(t('connection.retrying', 'Disconnected from server. Retrying...'));
            }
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
let Toasts;
let Loading;
let ConfirmDialog;
let KeyboardShortcuts;
let Tooltips;
let connectionManager;

function initApp() {
    // Initialize utility classes first (Loading must be first to hide the overlay)
    Toasts = new ToastNotificationSystem();
    Loading = new LoadingOverlay();
    ConfirmDialog = new ConfirmationDialog();
    KeyboardShortcuts = new KeyboardShortcutsManager();
    Tooltips = new TooltipManager();
    
    // Initialize i18n after Loading is ready
    if (window.I18n) I18n.init();

    let savedSettings = {};
    try {
        savedSettings = JSON.parse(window.SafeStorage?.get('cc-settings') || '{}');
    } catch {
        savedSettings = {};
    }

    // Initialize API client
    const apiBaseUrl = savedSettings.apiUrl || window.SafeStorage?.get('api-base-url') || '/api';
    AppState.api = new APIClient(apiBaseUrl);
    AppState.api.setTimeout(savedSettings.apiTimeout);
    AppState.sse = new SSEManager('');
    
    // Initialize components
    router = new Router();
    Notifications = new NotificationSystem();
    
    // Initialize Views
    AppState.projectsView = new ProjectsView();
    window.ProjectsViewInstance = AppState.projectsView;
    
    AppState.agentsView = new AgentsView();
    window.AgentsViewInstance = AppState.agentsView;
    AppState.agentsView.startAutoRefresh();
    
    AppState.rolesView = new RolesView();
    window.RolesViewInstance = AppState.rolesView;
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
    Toasts.info('Welcome to Code-Coder WebUI! Press ? for keyboard shortcuts.', {
        duration: 5000
    });
    
    // Setup SSE connections for real-time updates
    setupRealtimeUpdates();
    
    // Start auto-refresh for projects
    AppState.projectsView.startAutoRefresh();

    // Load app version from API
    AppState.api.fetch('/health').then(data => {
        const version = data?.version || data?.data?.version || null;
        const el = document.getElementById('app-version');
        if (el) el.textContent = version ? 'v' + version : '';
    }).catch(() => {});

    // Expose globals for debugging
    window.AppState = AppState;
    window.Toasts = Toasts;
    window.Loading = Loading;
    window.ConfirmDialog = ConfirmDialog;
    document.dispatchEvent(new CustomEvent('app:ready'));
}

function setupRealtimeUpdates() {
    // Connect to notifications stream
    try {
        AppState.sse.connectNotifications(
            (data) => {
                if (data.type === 'info') Toasts.info(data.message);
                else if (data.type === 'success') Toasts.success(data.message);
                else if (data.type === 'warning') Toasts.warning(data.message);
                else if (data.type === 'error') Toasts.error(data.message);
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

// Handle visibility change for performance
document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
        // Pause auto-refresh when tab is hidden
        AppState.projectsView?.stopAutoRefresh?.();
        AppState.agentsView?.stopAutoRefresh?.();
        AppState.rolesView?.stopAutoRefresh?.();
    } else {
        // Resume when tab is visible
        AppState.projectsView?.startAutoRefresh?.();
        AppState.agentsView?.startAutoRefresh?.();
        AppState.rolesView?.startAutoRefresh?.();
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

// Handle errors globally
window.addEventListener('error', (e) => {
    console.error('Global error:', e.error);
    Toasts?.error('An unexpected error occurred. Please refresh the page.');
});

window.addEventListener('unhandledrejection', (e) => {
    console.error('Unhandled rejection:', e.reason);
    Toasts?.error('An unexpected error occurred. Please refresh the page.');
});
