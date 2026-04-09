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
        document.getElementById('logs-refresh')?.addEventListener('click', () => this.loadLogs());
        document.getElementById('logs-download')?.addEventListener('click', () => this.downloadLogs());

        // Tab switching — scope to the dashboard view only
        const dashView = document.getElementById('view-dashboard');
        if (dashView) {
            dashView.querySelectorAll('.dashboard-tab').forEach(tab => {
                tab.addEventListener('click', (e) => this.switchTab(e.target.closest('[data-tab]').dataset.tab));
            });
        }
    }

    /**
     * Switch between dashboard tabs
     */
    switchTab(tabName) {
        const dashView = document.getElementById('view-dashboard');
        if (!dashView) return;

        // Update tab buttons (scoped to dashboard view)
        dashView.querySelectorAll('.dashboard-tab').forEach(tab => {
            tab.classList.toggle('active', tab.dataset.tab === tabName);
            tab.setAttribute('aria-selected', tab.dataset.tab === tabName ? 'true' : 'false');
        });

        // Update tab panels (scoped to dashboard view)
        dashView.querySelectorAll('.dashboard-panel').forEach(panel => {
            panel.classList.toggle('active', panel.dataset.panel === tabName);
            if (panel.dataset.panel === tabName) {
                panel.removeAttribute('hidden');
            } else {
                panel.setAttribute('hidden', '');
            }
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
        Notifications.success(window.I18n ? I18n.t('common.refresh') : 'Refresh');
    }

    /**
     * Load main dashboard data
     */
    async loadDashboardData() {
        try {
            const result = await AppState.api.getDashboard();
            const data = result.data;
            this.renderDashboard(data);
        } catch (error) {
            console.error('Failed to load dashboard:', error);
            Notifications.error(t('dashboardDynamic.failedLoadDashboard', 'Failed to load dashboard data'));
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
                    <p>${t('dashboardDynamic.noActiveProject', 'No active project')}</p>
                    <small>${t('dashboardDynamic.selectProject', 'Select a project to activate it')}</small>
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
        ` : `<small>${t('dashboardDynamic.diskUnavailable', 'Disk usage unavailable')}</small>`;

        container.innerHTML = `
            <div class="active-project-details">
                <div class="project-header">
                    <i class="fas fa-folder-open"></i>
                    <h3>${this.escapeHtml(project.name)}</h3>
                    <span class="badge success">${t('dashboardDynamic.active', 'Active')}</span>
                </div>
                <div class="project-path">
                    <i class="fas fa-map-marker-alt"></i>
                    <code>${this.escapeHtml(project.path)}</code>
                </div>
                <div class="project-stats">
                    <div class="stat-item">
                        <span class="stat-label">${t('dashboardDynamic.files', 'Files')}</span>
                        <span class="stat-value">${project.file_count || '?'}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">${t('dashboardDynamic.diskUsage', 'Disk Usage')}</span>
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

        const statusClass = ['running', 'recovering', 'starting', 'dispatch', 'warmup'].includes(status.overall_status) ? 'success' :
                           ['idle', 'resumeable'].includes(status.overall_status) ? 'info' :
                           ['stopping', 'paused', 'degraded', 'slow'].includes(status.overall_status) ? 'warning' : 'warning';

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
                    ${this.escapeHtml(status.overall_status)}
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
                    <span>${t('dashboardDynamic.noRecentActivity', 'No recent activity')}</span>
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
                <span class="stat-label">${t('dashboardDynamic.memory', 'Memory')}</span>
                <div class="progress-bar">
                    <div class="progress-fill" style="width: ${stats.memory.percent_used}%"></div>
                </div>
                <span class="stat-value">${this.formatBytes(stats.memory.used)} / ${this.formatBytes(stats.memory.total)}</span>
            </div>
        ` : `<div class="stat-row"><span class="stat-label">${t('dashboardDynamic.memory', 'Memory')}</span><span>${t('dashboardDynamic.unavailable', 'Unavailable')}</span></div>`;

        const diskHtml = stats.disk_usage ? `
            <div class="stat-row">
                <span class="stat-label">${t('dashboardDynamic.homeDisk', 'Home Disk')}</span>
                <div class="progress-bar">
                    <div class="progress-fill" style="width: ${stats.disk_usage.percent_used}%"></div>
                </div>
                <span class="stat-value">${stats.disk_usage.percent_used}% ${t('dashboardDynamic.used', 'used')}</span>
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
            const result = await AppState.api.getDashboardMetrics();
            this.renderMetrics(result.data);
        } catch (error) {
            console.error('Failed to load metrics:', error);
        }
    }

    /**
     * Render metrics section with Chart.js charts
     */
    renderMetrics(metrics) {
        const container = document.getElementById('metrics-panel');
        if (!container) return;

        const runtime = metrics.runtime || {};
        const config = metrics.config || {};
        const parallel = metrics.parallel || {};
        const system = metrics.system || {};

        const statusColor = {
            running: '#22c55e',
            idle: '#64748b',
            error: '#ef4444',
            paused: '#f59e0b',
        };

        // Build KPI row
        const kpis = [
            { label: t('dashboardDynamic.status', 'Status'), value: runtime.status || 'idle', icon: 'circle', color: statusColor[runtime.status] || '#64748b' },
            { label: t('dashboardDynamic.loop', 'Loop'), value: runtime.loop ?? 0, icon: 'sync-alt', color: '#3b82f6' },
            { label: t('dashboardDynamic.bossAgent', 'Boss Agent'), value: config.boss || 'none', icon: 'user-cog', color: '#8b5cf6' },
            { label: t('dashboardDynamic.workers', 'Workers'), value: config.parallel_workers ?? 0, icon: 'layer-group', color: '#f59e0b' },
        ];

        container.innerHTML = `
            <div class="metrics-kpi-row">
                ${kpis.map(k => `
                    <div class="metric-kpi-card">
                        <i class="fas fa-${k.icon}" style="color:${k.color}"></i>
                        <div class="kpi-value">${this.escapeHtml(String(k.value))}</div>
                        <div class="kpi-label">${k.label}</div>
                    </div>
                `).join('')}
            </div>
            <div class="metrics-charts-row">
                <div class="chart-card">
                    <h4><i class="fas fa-tasks"></i> ${t('dashboardDynamic.taskQueue', 'Task Queue')}</h4>
                    <div class="chart-container"><canvas id="chart-tasks"></canvas></div>
                </div>
                <div class="chart-card">
                    <h4><i class="fas fa-memory"></i> ${t('dashboardDynamic.systemResources', 'System Resources')}</h4>
                    <div class="chart-container"><canvas id="chart-resources"></canvas></div>
                </div>
                <div class="chart-card">
                    <h4><i class="fas fa-robot"></i> ${t('dashboardDynamic.agentActivity', 'Agent Activity')}</h4>
                    <div class="chart-container"><canvas id="chart-agents"></canvas></div>
                </div>
            </div>
        `;

        // Destroy old charts
        if (this._charts) {
            Object.values(this._charts).forEach(c => c.destroy());
        }
        this._charts = {};

        // Chart: Task Queue doughnut
        const taskCtx = document.getElementById('chart-tasks');
        if (taskCtx) {
            const pending = parallel.task_queue_pending || 0;
            const running = parallel.task_queue_running || 0;
            const completed = parallel.task_queue_completed || 0;
            const total = Math.max(parallel.task_queue_total || (pending + running + completed), 1);
            this._charts.tasks = new Chart(taskCtx, {
                type: 'doughnut',
                data: {
                    labels: [t('dashboardDynamic.pending', 'Pending'), t('dashboardDynamic.running', 'Running'), t('dashboardDynamic.completed', 'Completed'), t('dashboardDynamic.idle', 'Idle')],
                    datasets: [{
                        data: [pending, running, completed, Math.max(total - pending - running - completed, 0)],
                        backgroundColor: ['#f59e0b', '#3b82f6', '#22c55e', '#e2e8f0'],
                        borderWidth: 2,
                    }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: true,
                    plugins: { legend: { position: 'bottom', labels: { font: { size: 11 } } } },
                },
            });
        }

        // Chart: System Resources bar
        const resCtx = document.getElementById('chart-resources');
        if (resCtx) {
            const mem = system.memory_percent ?? metrics.memory_percent ?? 0;
            const cpu = system.cpu_percent ?? metrics.cpu_percent ?? 0;
            const disk = system.disk_percent ?? metrics.disk_percent ?? 0;
            this._charts.resources = new Chart(resCtx, {
                type: 'bar',
                data: {
                    labels: [t('dashboardDynamic.memory', 'Memory'), 'CPU', 'Disk'],
                    datasets: [{
                        label: t('dashboardDynamic.usagePercent', 'Usage %'),
                        data: [mem, cpu, disk],
                        backgroundColor: [
                            mem > 80 ? '#ef4444' : mem > 60 ? '#f59e0b' : '#3b82f6',
                            cpu > 80 ? '#ef4444' : cpu > 60 ? '#f59e0b' : '#22c55e',
                            disk > 80 ? '#ef4444' : disk > 60 ? '#f59e0b' : '#8b5cf6',
                        ],
                        borderRadius: 4,
                    }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: true,
                    scales: {
                        y: { min: 0, max: 100, ticks: { callback: v => v + '%' } },
                    },
                    plugins: { legend: { display: false } },
                },
            });
        }

        // Chart: Agent Activity bar
        const agCtx = document.getElementById('chart-agents');
        if (agCtx) {
            const agentData = metrics.agents || {};
            const names = Object.keys(agentData).length
                ? Object.keys(agentData)
                : ['online', 'offline', 'configured'];
            const values = Object.keys(agentData).length
                ? Object.values(agentData)
                : [
                    metrics.agents_online || 0,
                    metrics.agents_offline || 0,
                    metrics.agents_configured || 0,
                  ];
            this._charts.agents = new Chart(agCtx, {
                type: 'bar',
                data: {
                    labels: names,
                    datasets: [{
                        label: t('dashboardDynamic.count', 'Count'),
                        data: values,
                        backgroundColor: '#8b5cf6',
                        borderRadius: 4,
                    }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: true,
                    scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } },
                    plugins: { legend: { display: false } },
                },
            });
        }
    }

    /**
     * Load and display system info
     */
    async loadSystemInfo() {
        try {
            const [infoResult, configResult] = await Promise.all([
                AppState.api.getSystemInfo(),
                AppState.api.getSystemConfig(),
            ]);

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
                <h4>${t('dashboardDynamic.versionInformation', 'Version Information')}</h4>
                <table class="info-table">
                    <tr><td>${t('dashboardDynamic.codeCoderVersion', 'Code-Coder Version')}</td><td>${info.version}</td></tr>
                    <tr><td>${t('dashboardDynamic.pythonVersion', 'Python Version')}</td><td>${this.escapeHtml(info.python_version.split(' ')[0])}</td></tr>
                    <tr><td>${t('dashboardDynamic.platform', 'Platform')}</td><td>${info.platform.system} ${info.platform.release}</td></tr>
                </table>
            </div>
            <div class="info-section">
                <h4>${t('dashboardDynamic.installedAgents', 'Installed Agents')} (${info.installed_agents.length})</h4>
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
                <h4>${t('dashboardDynamic.paths', 'Paths')}</h4>
                <table class="info-table">
                    <tr><td>${t('dashboardDynamic.coderHome', 'Coder Home')}</td><td><code>${this.escapeHtml(info.coder_home)}</code></td></tr>
                    <tr><td>${t('dashboardDynamic.configFile', 'Config File')}</td><td><code>${this.escapeHtml(info.config_file)}</code></td></tr>
                    <tr><td>${t('dashboardDynamic.logFile', 'Log File')}</td><td><code>${this.escapeHtml(info.log_file)}</code></td></tr>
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
                <h4>${t('dashboard.cards.configuration', 'Configuration')}</h4>
                <pre><code id="system-config-json"></code></pre>
            </div>
        `;
        const code = container.querySelector('#system-config-json');
        if (code) {
            code.textContent = JSON.stringify(config, null, 2);
        }
    }

    /**
     * Load and display logs
     */
    async loadLogs() {
        try {
            // First load existing logs
            const result = await AppState.api.getSystemLogs(50);

            if (result.success) {
                this.renderLogs(result.data.entries);
            }

            // Then start SSE stream for new logs
            this.startLogsStream();
        } catch (error) {
            console.error('Failed to load logs:', error);
        }
    }

    async downloadLogs() {
        try {
            const result = await AppState.api.getSystemLogs(500);
            if (!result.success) {
                throw new Error(result.error || t('dashboard.loading.logs', 'Failed to load logs'));
            }

            const entries = result.data.entries || [];
            const content = entries.map((entry) => {
                const timestamp = entry.timestamp || new Date().toISOString();
                const level = entry.level || 'INFO';
                return `[${timestamp}] ${level} ${entry.message || ''}`;
            }).join('\n');

            const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = `code-coder-logs-${new Date().toISOString().replace(/[:.]/g, '-')}.log`;
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
            URL.revokeObjectURL(url);
        } catch (error) {
            console.error('Failed to download logs:', error);
            Notifications.error(error.message || t('dashboardDynamic.failedDownloadLogs', 'Failed to download logs'));
        }
    }

    /**
     * Render logs
     */
    renderLogs(entries) {
        const container = document.getElementById('logs-container');
        if (!container) return;

        if (!entries || entries.length === 0) {
            container.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-terminal"></i>
                    <p>${t('dashboardDynamic.noLogsYet', 'No logs yet')}</p>
                    <small>${t('dashboardDynamic.liveStreamHint', 'The live stream will appear here once Code-Coder writes new log entries.')}</small>
                </div>
            `;
            return;
        }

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
                } else if (data.type === 'empty') {
                    this.renderLogs([]);
                    this.logsSSE?.close();
                    this.logsSSE = null;
                } else if (data.type === 'error') {
                    Notifications.error(data.message || t('dashboardDynamic.failedStreamLogs', 'Failed to stream logs'));
                    this.logsSSE?.close();
                    this.logsSSE = null;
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
        this.stopAutoRefresh();
        this.refreshDashboard();
        let settings = {};
        try {
            settings = JSON.parse(window.SafeStorage?.get('cc-settings') || '{}');
        } catch {}
        if (settings.autoRefresh === false) {
            return;
        }
        const seconds = Number.parseInt(settings.refreshInterval, 10);
        const intervalMs = Number.isFinite(seconds) && seconds >= 5 ? seconds * 1000 : 30000;
        this.refreshInterval = setInterval(() => {
            this.loadDashboardData();
        }, intervalMs);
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

let dashboardView = null;

function initDashboardView() {
    if (!dashboardView) {
        dashboardView = new DashboardView();
        window.dashboardView = dashboardView;
    }
    return dashboardView;
}

document.addEventListener('app:ready', initDashboardView, { once: true });

// Cleanup on page unload
window.addEventListener('beforeunload', () => {
    dashboardView?.stopAutoRefresh();
});
