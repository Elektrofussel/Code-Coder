/**
 * Code-Coder WebUI - Orchestrator Module
 * Handles orchestrator control, status monitoring, and log streaming
 */

class OrchestratorManager {
    constructor() {
        this.currentProject = null;
        this.status = 'idle';
        this.logs = [];
        this.logSubscription = null;
        this.sseConnection = null;
        this.statusCheckInterval = null;
        
        // Initialize when DOM is ready
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', () => this.init());
        } else {
            this.init();
        }
    }

    /**
     * Initialize the orchestrator manager
     */
    init() {
        this.setupEventListeners();
        this.setupLogViewer();
        this.startStatusPolling();
    }

    /**
     * Setup event listeners for orchestrator controls
     */
    setupEventListeners() {
        // Run controls
        const startBtn = document.getElementById('orch-start-btn');
        const pauseBtn = document.getElementById('orch-pause-btn');
        const resumeBtn = document.getElementById('orch-resume-btn');
        const stopBtn = document.getElementById('orch-stop-btn');

        if (startBtn) {
            startBtn.addEventListener('click', () => this.startRun());
        }
        if (pauseBtn) {
            pauseBtn.addEventListener('click', () => this.pauseRun());
        }
        if (resumeBtn) {
            resumeBtn.addEventListener('click', () => this.resumeRun());
        }
        if (stopBtn) {
            stopBtn.addEventListener('click', () => this.stopRun());
        }

        // Log viewer controls
        const clearLogsBtn = document.getElementById('orch-clear-logs');
        const autoScrollToggle = document.getElementById('orch-auto-scroll');

        if (clearLogsBtn) {
            clearLogsBtn.addEventListener('click', () => this.clearLogs());
        }
        if (autoScrollToggle) {
            autoScrollToggle.addEventListener('change', (e) => {
                this.autoScroll = e.target.checked;
            });
        }

        // Project selector change
        document.addEventListener('projectChanged', (e) => {
            this.setProject(e.detail.projectId);
        });
    }

    /**
     * Setup the log viewer component
     */
    setupLogViewer() {
        const logContainer = document.getElementById('orch-log-container');
        if (logContainer) {
            this.logContainer = logContainer;
            this.autoScroll = true;
        }
    }

    /**
     * Set the current project
     */
    setProject(projectId) {
        const previousProject = this.currentProject;
        if (previousProject && previousProject !== projectId) {
            this.stopLogStreaming();
        }
        this.currentProject = projectId;
        
        // Update project display
        const projectDisplay = document.getElementById('orch-current-project');
        if (projectDisplay) {
            if (projectId) {
                const project = window.AppState?.projects?.find(p => p.id === projectId);
                projectDisplay.textContent = project ? project.name : t('orchestrator.unknownProject', 'Unknown project');
            } else {
                projectDisplay.textContent = t('orchestrator.noProjectSelected', 'No project selected');
            }
        }

        // Clear logs for new project
        this.clearLogs();
        if (!projectId) {
            this.updateStatus({
                status: 'idle',
                duration: null,
                projectId: null,
                isRunning: false,
                errorMessage: null,
            });
            return;
        }
        
        // Check status for this project
        this.checkStatus();
    }

    /**
     * Start periodic status polling
     */
    startStatusPolling() {
        this.checkStatus();
        this.statusCheckInterval = setInterval(() => {
            this.checkStatus();
        }, 3000);
    }

    /**
     * Stop status polling
     */
    stopStatusPolling() {
        if (this.statusCheckInterval) {
            clearInterval(this.statusCheckInterval);
            this.statusCheckInterval = null;
        }
    }

    /**
     * Check orchestrator status
     */
    async checkStatus() {
        if (
            window.AppState?.currentView !== 'orchestrator' &&
            !this.isActiveStatus(this.status) &&
            this.status !== 'paused'
        ) {
            return;
        }

        try {
            const result = await AppState.api.getOrchestratorStatus(this.currentProject);

            if (result.success && result.data) {
                this.updateStatus(result.data);
            }
        } catch (error) {
            console.error('Failed to check orchestrator status:', error);
        }
    }

    /**
     * Update UI based on status
     */
    updateStatus(data) {
        const prevStatus = this.status;
        this.status = data.status;

        // Update status display
        const statusEl = document.getElementById('orch-status');
        if (statusEl) {
            statusEl.textContent = data.status.charAt(0).toUpperCase() + data.status.slice(1);
            statusEl.className = `orch-status ${data.status}`;
        }

        // Update duration display
        const durationEl = document.getElementById('orch-duration');
        if (durationEl && data.duration) {
            durationEl.textContent = this.formatDuration(data.duration);
        }

        // Update project info
        if (data.projectId) {
            const projectDisplay = document.getElementById('orch-current-project');
            if (projectDisplay) {
                const project = window.AppState?.projects?.find(p => p.id === data.projectId);
                projectDisplay.textContent = project ? project.name : data.projectId;
            }
        }

        // Update button states
        this.updateButtonStates();

        // Start/stop log streaming based on status
        if (data.isRunning && !this.sseConnection) {
            this.startLogStreaming();
        } else if (!data.isRunning && this.sseConnection) {
            this.stopLogStreaming();
        }

        // Show notification on status change
        if (prevStatus !== data.status && prevStatus !== 'unknown') {
            if (data.status === 'error') {
                Notifications?.error(t('orchestrator.errorToast', 'Orchestrator error: {error}', { error: data.errorMessage || t('common.unknown', 'Unknown') }));
            } else if (data.status === 'stopping') {
                Notifications?.info(t('orchestrator.stoppingToast', 'Orchestrator stopping...'));
            } else if (data.status === 'idle' && prevStatus === 'running') {
                Notifications?.success(t('orchestrator.completedToast', 'Orchestrator run completed'));
            } else if (data.status === 'idle' && prevStatus === 'stopping') {
                Notifications?.success(t('orchestrator.stoppedToast', 'Orchestrator stopped'));
            }
        }
    }

    /**
     * Update control button states based on current status
     */
    updateButtonStates() {
        const startBtn = document.getElementById('orch-start-btn');
        const pauseBtn = document.getElementById('orch-pause-btn');
        const resumeBtn = document.getElementById('orch-resume-btn');
        const stopBtn = document.getElementById('orch-stop-btn');

        const isRunning = this.isActiveStatus(this.status);
        const isPaused = this.status === 'paused';
        const isStopping = this.status === 'stopping';
        const canResume = ['paused', 'resumeable'].includes(this.status);
        const isStartable = ['idle', 'resumeable', 'error'].includes(this.status);
        const hasProject = !!this.currentProject;

        if (startBtn) {
            startBtn.disabled = !isStartable || !hasProject;
        }
        if (pauseBtn) {
            pauseBtn.disabled = !isRunning || isStopping;
        }
        if (resumeBtn) {
            resumeBtn.disabled = !canResume || isStopping;
        }
        if (stopBtn) {
            stopBtn.disabled = isStopping || (!isRunning && !isPaused);
        }
    }

    isActiveStatus(status) {
        return [
            'running',
            'warmup',
            'recovering',
            'dispatch',
            'starting',
            'slow',
            'degraded',
            'stopping',
        ].includes(status);
    }

    /**
     * Start orchestrator run
     */
    async startRun() {
        if (!this.currentProject) {
            Notifications?.error(t('orchestrator.selectProjectFirst', 'Please select a project first'));
            return;
        }

        try {
            const result = await AppState.api.startOrchestrator(this.currentProject, []);

            if (result.success) {
                Notifications?.success(t('orchestrator.startedToast', 'Orchestrator started'));
                this.updateStatus(result.data);
                this.startLogStreaming();
            } else {
                Notifications?.error(result.error || t('orchestrator.failedStart', 'Failed to start orchestrator'));
            }
        } catch (error) {
            console.error('Failed to start orchestrator:', error);
            Notifications?.error(error.message || t('orchestrator.failedStart', 'Failed to start orchestrator'));
        }
    }

    /**
     * Pause orchestrator run
     */
    async pauseRun() {
        if (!this.currentProject) return;

        try {
            const result = await AppState.api.pauseOrchestrator(this.currentProject);

            if (result.success) {
                Notifications?.info(t('orchestrator.pauseRequested', 'Pause requested'));
                await this.checkStatus();
            } else {
                Notifications?.error(result.error || t('orchestrator.failedPause', 'Failed to pause orchestrator'));
            }
        } catch (error) {
            console.error('Failed to pause orchestrator:', error);
            Notifications?.error(error.message || t('orchestrator.failedPause', 'Failed to pause orchestrator'));
        }
    }

    /**
     * Resume orchestrator run
     */
    async resumeRun() {
        if (!this.currentProject) return;

        try {
            const result = await AppState.api.resumeOrchestrator(this.currentProject);

            if (result.success) {
                Notifications?.success(result.message || t('orchestrator.resumedToast', 'Orchestrator resumed'));
                this.updateStatus(result.data);
            } else {
                Notifications?.error(result.error || t('orchestrator.failedResume', 'Failed to resume orchestrator'));
            }
        } catch (error) {
            console.error('Failed to resume orchestrator:', error);
            Notifications?.error(error.message || t('orchestrator.failedResume', 'Failed to resume orchestrator'));
        }
    }

    /**
     * Stop orchestrator run
     */
    async stopRun(force = false) {
        if (!this.currentProject) return;

        try {
            const result = await AppState.api.stopOrchestrator(this.currentProject, force);

            if (result.success) {
                Notifications?.info(t('orchestrator.stopRequested', 'Stop requested'));
                this.updateStatus(result.data);
            } else {
                Notifications?.error(result.error || t('orchestrator.failedStop', 'Failed to stop orchestrator'));
            }
        } catch (error) {
            console.error('Failed to stop orchestrator:', error);
            Notifications?.error(error.message || t('orchestrator.failedStop', 'Failed to stop orchestrator'));
        }
    }

    /**
     * Start streaming logs via SSE
     */
    startLogStreaming() {
        if (this.sseConnection) return;

        const params = new URLSearchParams();
        if (this.currentProject) {
            params.append('project', this.currentProject);
        }

        const url = `/api/orchestrator/logs/stream?${params.toString()}`;
        this.sseConnection = new EventSource(url);

        this.sseConnection.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);

                if (data.type === 'log') {
                    this.appendLog(data.message);
                } else if (data.type === 'status') {
                    this.updateStatus(data.data);
                } else if (data === '[DONE]') {
                    this.stopLogStreaming();
                }
            } catch (error) {
                // Handle non-JSON messages
                if (event.data !== '[DONE]') {
                    this.appendLog(event.data);
                }
            }
        };

        this.sseConnection.onerror = (error) => {
            console.error('SSE error:', error);
            this.stopLogStreaming();
        };
    }

    /**
     * Stop log streaming
     */
    stopLogStreaming() {
        if (this.sseConnection) {
            this.sseConnection.close();
            this.sseConnection = null;
        }
    }

    /**
     * Append a log line to the viewer
     */
    appendLog(line) {
        this.logs.push(line);
        
        if (this.logContainer) {
            const logLine = document.createElement('div');
            logLine.className = 'log-line';
            
            // Add syntax highlighting for common log patterns
            let formattedLine = this.escapeHtml(line);
            formattedLine = formattedLine.replace(/\[ERROR\]/gi, '<span class="log-error">[ERROR]</span>');
            formattedLine = formattedLine.replace(/\[WARN\]/gi, '<span class="log-warning">[WARN]</span>');
            formattedLine = formattedLine.replace(/\[INFO\]/gi, '<span class="log-info">[INFO]</span>');
            formattedLine = formattedLine.replace(/\[SUCCESS\]/gi, '<span class="log-success">[SUCCESS]</span>');
            
            logLine.innerHTML = formattedLine;
            this.logContainer.appendChild(logLine);

            // Auto-scroll if enabled
            if (this.autoScroll) {
                this.logContainer.scrollTop = this.logContainer.scrollHeight;
            }

            // Limit number of log lines in DOM for performance
            while (this.logContainer.children.length > 1000) {
                this.logContainer.removeChild(this.logContainer.firstChild);
            }
        }
    }

    /**
     * Clear all logs
     */
    clearLogs() {
        this.logs = [];
        if (this.logContainer) {
            this.logContainer.innerHTML = '';
        }
    }

    /**
     * Format duration in seconds to readable string
     */
    formatDuration(seconds) {
        if (!seconds) return '00:00';
        
        const mins = Math.floor(seconds / 60);
        const secs = Math.floor(seconds % 60);
        const hours = Math.floor(mins / 60);
        
        if (hours > 0) {
            return `${hours}:${String(mins % 60).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
        }
        return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    }

    /**
     * Escape HTML special characters
     */
    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    /**
     * Cleanup resources
     */
    destroy() {
        this.stopStatusPolling();
        this.stopLogStreaming();
    }
}

// Initialize global instance
window.OrchestratorManager = new OrchestratorManager();
