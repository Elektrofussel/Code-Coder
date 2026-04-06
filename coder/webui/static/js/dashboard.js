/**
 * Code-Coder WebUI - Dashboard Module
 * Handles dashboard view rendering and updates
 */

class DashboardView {
    constructor() {
        this.refreshInterval = null;
        this.metricsChart = null;
        this.logsSSE = null;
        this.init();
    }

    init() {
        this.setupEventListeners();
        this.startAutoRefresh();
    }

    setupEventListeners() {
        // Refresh button
        const refreshBtn = document.getElementById('dashboard-refresh');
        if (refreshBtn) {
            refreshBtn.addEventListener('click', () => this.refreshDashboard());
        }

        // Tab switching
        const tabs = document.querySelectorAll('.dashboard-tab');
        tabs.forEach(tab => {
            tab.addEventListener('click', (e) => this.switchTab(e.target.dataset.tab));
        });
    }

    /**
     * Switch between dashboard tabs
     */
    switchTab(tabName) {
        // Update tab buttons
        document.querySelectorAll('.dashboard-tab').forEach(tab => {
            tab.classList.toggle('active', tab.dataset.tab === tabName);
        });

        // Update tab panels
        document.querySelectorAll('.dashboard-panel').forEach(panel => {
            panel.classList.toggle('active', panel.dataset.panel === tabName);
        });

        // Load tab-specific data
        if (tabName === 'metrics') {
            this.loadMetrics();
        } else if (tabName === 'logs') {
            this.loadLogs();
        } else if (tabName === 'system') {
            this.loadSystemInfo();
        }
    }

    /**
     * Refresh all dashboard data
     */
    async refreshDashboard() {
        await Promise.all([
            this.loadDashboardData(),
            this.loadMetrics(),
            this.loadSystemInfo(),
        ]);
        Notifications.success('Dashboard refreshed');
    }

    /**
     * Load main dashboard data
     */
    async loadDashboardData() {
        try {
            const response = await fetch('/api/dashboard');
            const result = await response.json();

            if (!result.success) {
                throw new Error(result.error || 'Failed to load dashboard');
            }

            const data = result.data;
            this.renderDashboard(data);
        } catch (error) {
            console.error('Failed to load dashboard:', error);
            Notifications.error('Failed to load dashboard data');
        }
    }

    /**
     * Render dashboard with data
     */
    renderDashboard(data) {
        // Update summary stats
        this.updateSummaryStats(data.summary);

        // Render active project
        this.renderActiveProject(data.active_project);

        // Render agent status
        this.renderAgentStatus(data.agent_status);

        // Render recent activity
        this.renderRecentActivity(data.recent_activity);

        // Render system stats
        this.renderSystemStats(data.system_stats);
    }

    /**
     * Update summary statistics
     */
    updateSummaryStats(summary) {
        const elements = {
            'stat-projects': summary.total_projects || 0,
            'stat-agents': summary.online_agents || 0,
            'stat-tasks': summary.pending_tasks || '-',
        };

        Object.entries(elements).forEach(([id, value]) => {
            const el = document.getElementById(id);
            if (el) {
                el.textContent = value;
            }
        });
    }

    /**
     * Render active project section
     */
    renderActiveProject(project) {
        const container = document.getElementById('active-project-card');
        if (!container) return;

        if (!project) {
            container.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-folder-open"></i>
                    <p>No active project</p>
                    <small>Select a project to activate it</small>
                </div>
            `;
            return;
        }

        const diskUsage = project.disk_usage;
        const diskBar = diskUsage ? `
            <div class="progress-bar">
                <div class="progress-fill" style="width: ${diskUsage.percent_used}%"></div>
            </div>
            <div class="progress-labels">
                <span>${this.formatBytes(diskUsage.used)} used</span>
                <span>${diskUsage.percent_used}%</span>
            </div>
        ` : '<small>Disk usage unavailable</small>';

        container.innerHTML = `
            <div class="active-project-details">
                <div class="project-header">
                    <i class="fas fa-folder-open"></i>
                    <h3>${this.escapeHtml(project.name)}</h3>
                    <span class="badge success">Active</span>
                </div>
                <div class="project-path">
                    <i class="fas fa-map-marker-alt"></i>
                    <code>${this.escapeHtml(project.path)}</code>
                </div>
                <div class="project-stats">
                    <div class="stat-item">
                        <span class="stat-label">Files</span>
                        <span class="stat-value">${project.file_count || '?'}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Disk Usage</span>
                        ${diskBar}
                    </div>
                </div>
            </div>
        `;
    }

    /**
     * Render agent status section
     */
    renderAgentStatus(status) {
        const container = document.getElementById('agent-status-card');
        if (!container) return;

        const statusClass = status.overall_status === 'running' ? 'success' :
                           status.overall_status === 'idle' ? 'info' : 'warning';

        const agentsList = status.agents.map(agent => `
            <div class="agent-item-mini ${agent.is_configured ? 'configured' : ''} ${agent.is_online ? 'online' : ''}">
                <div class="agent-icon">
                    <i class="fas fa-robot"></i>
                    ${agent.is_online ? '<span class="status-dot online"></span>' : ''}
                </div>
                <div class="agent-info-mini">
                    <span class="agent-name">${this.escapeHtml(agent.name)}</span>
                    <span class="agent-model">${this.escapeHtml(agent.model)}</span>
                </div>
                <div class="agent-roles">
                    ${agent.roles.map(r => `<span class="role-badge ${r}">${r}</span>`).join('')}
                </div>
            </div>
        `).join('');

        container.innerHTML = `
            <div class="agent-status-header">
                <span class="status-badge ${statusClass}">
                    <i class="fas fa-circle"></i>
                    ${status.overall_status}
                </span>
                <span class="agent-count">
                    ${status.total_online}/${status.total_configured} online
                </span>
            </div>
            <div class="agents-list-mini">
                ${agentsList}
            </div>
        `;
    }

    /**
     * Render recent activity
     */
    renderRecentActivity(activities) {
        const container = document.getElementById('activity-list');
        if (!container) return;

        if (!activities || activities.length === 0) {
            container.innerHTML = `
                <div class="activity-item empty">
                    <i class="fas fa-info-circle"></i>
                    <span>No recent activity</span>
                </div>
            `;
            return;
        }

        const icons = {
            project_access: 'folder-open',
            log: 'terminal',
            agent_start: 'play',
            agent_stop: 'stop',
            task_complete: 'check-circle',
            error: 'exclamation-circle',
        };

        const activityItems = activities.map(activity => {
            const icon = icons[activity.type] || 'circle';
            const time = this.formatRelativeTime(activity.timestamp);
            
            return `
                <div class="activity-item ${activity.level?.toLowerCase() || ''}">
                    <i class="fas fa-${icon}"></i>
                    <div class="activity-content">
                        <span class="activity-title">${this.escapeHtml(activity.title)}</span>
                        <span class="activity-time">${time}</span>
                    </div>
                </div>
            `;
        }).join('');

        container.innerHTML = activityItems;
    }

    /**
     * Render system stats
     */
    renderSystemStats(stats) {
        const container = document.getElementById('system-stats-card');
        if (!container) return;

        const memoryHtml = stats.memory ? `
            <div class="stat-row">
                <span class="stat-label">Memory</span>
                <div class="progress-bar">
                    <div class="progress-fill" style="width: ${stats.memory.percent_used}%"></div>
                </div>
                <span class="stat-value">${this.formatBytes(stats.memory.used)} / ${this.formatBytes(stats.memory.total)}</span>
            </div>
        ` : '<div class="stat-row"><span class="stat-label">Memory</span><span>Unavailable</span></div>';

        const diskHtml = stats.disk_usage ? `
            <div class="stat-row">
                <span class="stat-label">Home Disk</span>
                <div class="progress-bar">
                    <div class="progress-fill" style="width: ${stats.disk_usage.percent_used}%"></div>
                </div>
                <span class="stat-value">${stats.disk_usage.percent_used}% used</span>
            </div>
        ` : '';

        container.innerHTML = `
            <div class="system-stats">
                ${memoryHtml}
                ${diskHtml}
            </div>
        `;
    }

    /**
     * Load and display metrics
     */
    async loadMetrics() {
        try {
            const response = await fetch('/api/dashboard/metrics');
            const result = await response.json();

            if (!result.success) {
                throw new Error(result.error || 'Failed to load metrics');
            }

            this.renderMetrics(result.data);
        } catch (error) {
            console.error('Failed to load metrics:', error);
        }
    }

    /**
     * Render metrics section
     */
    renderMetrics(metrics) {
        const container = document.getElementById('metrics-panel');
        if (!container) return;

        const runtime = metrics.runtime || {};
        const config = metrics.config || {};
        const parallel = metrics.parallel || {};

        container.innerHTML = `
            <div class="metrics-grid">
                <div class="metric-card">
                    <h4>Runtime Status</h4>
                    <div class="metric-value status-${runtime.status || 'idle'}">
                        ${runtime.status || 'idle'}
                    </div>
                    <div class="metric-detail">Loop: ${runtime.loop || 0}</div>
                </div>
                <div class="metric-card">
                    <h4>Active Agents</h4>
                    <div class="metric-value">${config.boss || '-'}</div>
                    <div class="metric-detail">Boss Agent</div>
                </div>
                <div class="metric-card">
                    <h4>Parallel Mode</h4>
                    <div class="metric-value">${config.parallel_enabled ? 'ON' : 'OFF'}</div>
                    <div class="metric-detail">${config.parallel_workers || 0} workers</div>
                </div>
                ${parallel.task_queue_total !== undefined ? `
                <div class="metric-card">
                    <h4>Task Queue</h4>
                    <div class="metric-value">${parallel.task_queue_pending || 0}</div>
                    <div class="metric-detail">${parallel.task_queue_total} total</div>
                </div>
                ` : ''}
            </div>
            <div class="metrics-raw">
                <h4>Raw Metrics</h4>
                <pre><code>${JSON.stringify(metrics, null, 2)}</code></pre>
            </div>
        `;
    }

    /**
     * Load and display system info
     */
    async loadSystemInfo() {
        try {
            const [infoResponse, configResponse] = await Promise.all([
                fetch('/api/system/info'),
                fetch('/api/system/config'),
            ]);

            const infoResult = await infoResponse.json();
            const configResult = await configResponse.json();

            if (infoResult.success) {
                this.renderSystemInfo(infoResult.data);
            }
            if (configResult.success) {
                this.renderConfig(configResult.data);
            }
        } catch (error) {
            console.error('Failed to load system info:', error);
        }
    }

    /**
     * Render system info section
     */
    renderSystemInfo(info) {
        const container = document.getElementById('system-info-panel');
        if (!container) return;

        container.innerHTML = `
            <div class="info-section">
                <h4>Version Information</h4>
                <table class="info-table">
                    <tr><td>Code-Coder Version</td><td>${info.version}</td></tr>
                    <tr><td>Python Version</td><td>${this.escapeHtml(info.python_version.split(' ')[0])}</td></tr>
                    <tr><td>Platform</td><td>${info.platform.system} ${info.platform.release}</td></tr>
                </table>
            </div>
            <div class="info-section">
                <h4>Installed Agents (${info.installed_agents.length})</h4>
                <div class="agents-table">
                    ${info.installed_agents.map(agent => `
                        <div class="agent-row">
                            <span class="agent-name">${this.escapeHtml(agent.name)}</span>
                            <span class="agent-model">${this.escapeHtml(agent.model)}</span>
                        </div>
                    `).join('')}
                </div>
            </div>
            <div class="info-section">
                <h4>Paths</h4>
                <table class="info-table">
                    <tr><td>Coder Home</td><td><code>${this.escapeHtml(info.coder_home)}</code></td></tr>
                    <tr><td>Config File</td><td><code>${this.escapeHtml(info.config_file)}</code></td></tr>
                    <tr><td>Log File</td><td><code>${this.escapeHtml(info.log_file)}</code></td></tr>
                </table>
            </div>
        `;
    }

    /**
     * Render configuration section
     */
    renderConfig(config) {
        const container = document.getElementById('config-panel');
        if (!container) return;

        container.innerHTML = `
            <div class="config-section">
                <h4>Configuration</h4>
                <pre><code>${JSON.stringify(config, null, 2)}</code></pre>
            </div>
        `;
    }

    /**
     * Load and display logs
     */
    async loadLogs() {
        try {
            // First load existing logs
            const response = await fetch('/api/system/logs/json?lines=50');
            const result = await response.json();

            if (result.success) {
                this.renderLogs(result.data.entries);
            }

            // Then start SSE stream for new logs
            this.startLogsStream();
        } catch (error) {
            console.error('Failed to load logs:', error);
        }
    }

    /**
     * Render logs
     */
    renderLogs(entries) {
        const container = document.getElementById('logs-container');
        if (!container) return;

        const logLines = entries.map(entry => {
            const levelClass = (entry.level || 'INFO').toLowerCase();
            const timestamp = entry.timestamp ? 
                new Date(entry.timestamp).toLocaleTimeString() : 
                new Date().toLocaleTimeString();
            
            return `
                <div class="log-line ${levelClass}">
                    <span class="log-timestamp">${timestamp}</span>
                    <span class="log-level">${entry.level || 'INFO'}</span>
                    <span class="log-message">${this.escapeHtml(entry.message)}</span>
                </div>
            `;
        }).join('');

        container.innerHTML = logLines;
        container.scrollTop = container.scrollHeight;
    }

    /**
     * Start SSE stream for logs
     */
    startLogsStream() {
        if (this.logsSSE) {
            this.logsSSE.close();
        }

        this.logsSSE = new EventSource('/api/system/logs?follow=true&lines=0');

        this.logsSSE.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                if (data.type === 'log') {
                    this.appendLogLine(data.data);
                }
            } catch (error) {
                console.error('Failed to parse log message:', error);
            }
        };

        this.logsSSE.onerror = (error) => {
            console.error('Logs SSE error:', error);
        };
    }

    /**
     * Append a single log line
     */
    appendLogLine(entry) {
        const container = document.getElementById('logs-container');
        if (!container) return;

        const levelClass = (entry.level || 'INFO').toLowerCase();
        const timestamp = entry.timestamp ? 
            new Date(entry.timestamp).toLocaleTimeString() : 
            new Date().toLocaleTimeString();

        const logLine = document.createElement('div');
        logLine.className = `log-line ${levelClass}`;
        logLine.innerHTML = `
            <span class="log-timestamp">${timestamp}</span>
            <span class="log-level">${entry.level || 'INFO'}</span>
            <span class="log-message">${this.escapeHtml(entry.message)}</span>
        `;

        container.appendChild(logLine);
        container.scrollTop = container.scrollHeight;

        // Limit number of log lines
        while (container.children.length > 500) {
            container.removeChild(container.firstChild);
        }
    }

    /**
     * Stop logs stream
     */
    stopLogsStream() {
        if (this.logsSSE) {
            this.logsSSE.close();
            this.logsSSE = null;
        }
    }

    /**
     * Start auto-refresh
     */
    startAutoRefresh() {
        this.refreshDashboard();
        this.refreshInterval = setInterval(() => {
            this.loadDashboardData();
        }, 30000); // Refresh every 30 seconds
    }

    /**
     * Stop auto-refresh
     */
    stopAutoRefresh() {
        if (this.refreshInterval) {
            clearInterval(this.refreshInterval);
            this.refreshInterval = null;
        }
        this.stopLogsStream();
    }

    /**
     * Utility: Format bytes to human readable
     */
    formatBytes(bytes, decimals = 2) {
        if (bytes === 0) return '0 B';
        const k = 1024;
        const dm = decimals < 0 ? 0 : decimals;
        const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
    }

    /**
     * Utility: Format relative time
     */
    formatRelativeTime(timestamp) {
        const date = new Date(timestamp);
        const now = new Date();
        const diff = Math.floor((now - date) / 1000);

        if (diff < 60) return 'just now';
        if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
        if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
        return `${Math.floor(diff / 86400)}d ago`;
    }

    /**
     * Utility: Escape HTML
     */
    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
}

// Initialize dashboard when DOM is ready
let dashboardView = null;

document.addEventListener('DOMContentLoaded', () => {
    dashboardView = new DashboardView();
});

// Cleanup on page unload
window.addEventListener('beforeunload', () => {
    if (dashboardView) {
        dashboardView.stopAutoRefresh();
    }
});
