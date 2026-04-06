/**
 * Code-Coder WebUI - API Client
 * Handles all communication with the backend API
 */

class APIClient {
    constructor(baseUrl = '/api/v1') {
        this.baseUrl = baseUrl;
        this.defaultOptions = {
            headers: {
                'Content-Type': 'application/json',
            },
        };
    }

    /**
     * Build full URL from endpoint
     */
    buildUrl(endpoint) {
        const cleanEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
        return `${this.baseUrl}${cleanEndpoint}`;
    }

    /**
     * Generic fetch wrapper with error handling
     */
    async fetch(endpoint, options = {}) {
        const url = this.buildUrl(endpoint);
        const fetchOptions = {
            ...this.defaultOptions,
            ...options,
            headers: {
                ...this.defaultOptions.headers,
                ...options.headers,
            },
        };

        if (options.body && typeof options.body === 'object') {
            fetchOptions.body = JSON.stringify(options.body);
        }

        try {
            const response = await fetch(url, fetchOptions);
            
            if (!response.ok) {
                const errorData = await response.json().catch(() => ({}));
                throw new APIError(
                    errorData.message || `HTTP ${response.status}: ${response.statusText}`,
                    response.status,
                    errorData
                );
            }

            // Return null for 204 No Content
            if (response.status === 204) {
                return null;
            }

            return await response.json();
        } catch (error) {
            if (error instanceof APIError) {
                throw error;
            }
            throw new APIError(error.message || 'Network error', 0);
        }
    }

    // ============================================
    // Projects API
    // ============================================

    /**
     * Get all projects
     */
    async getProjects() {
        return this.fetch('/projects');
    }

    /**
     * Get a specific project
     */
    async getProject(projectId) {
        return this.fetch(`/projects/${projectId}`);
    }

    /**
     * Create a new project
     */
    async createProject(name, description = '', path = null) {
        return this.fetch('/projects', {
            method: 'POST',
            body: { name, description, path },
        });
    }

    /**
     * Update a project
     */
    async updateProject(projectId, updates) {
        return this.fetch(`/projects/${projectId}`, {
            method: 'PATCH',
            body: updates,
        });
    }

    /**
     * Delete a project
     */
    async deleteProject(projectId) {
        return this.fetch(`/projects/${projectId}`, {
            method: 'DELETE',
        });
    }

    /**
     * Set active project
     */
    async setActiveProject(projectId) {
        return this.fetch(`/projects/${projectId}/activate`, {
            method: 'POST',
        });
    }

    /**
     * Get active project
     */
    async getActiveProject() {
        return this.fetch('/projects/active');
    }

    // ============================================
    // Agents API
    // ============================================

    /**
     * Get all agents
     */
    async getAgents() {
        return this.fetch('/agents');
    }

    /**
     * Get a specific agent
     */
    async getAgent(agentId) {
        return this.fetch(`/agents/${agentId}`);
    }

    /**
     * Get agents by status
     */
    async getAgentsByStatus(status) {
        return this.fetch(`/agents?status=${status}`);
    }

    /**
     * Start an agent
     */
    async startAgent(agentType, config = {}) {
        return this.fetch('/agents', {
            method: 'POST',
            body: { type: agentType, config },
        });
    }

    /**
     * Stop an agent
     */
    async stopAgent(agentId) {
        return this.fetch(`/agents/${agentId}/stop`, {
            method: 'POST',
        });
    }

    /**
     * Kill an agent
     */
    async killAgent(agentId) {
        return this.fetch(`/agents/${agentId}/kill`, {
            method: 'POST',
        });
    }

    /**
     * Pause an agent
     */
    async pauseAgent(agentId) {
        return this.fetch(`/agents/${agentId}/pause`, {
            method: 'POST',
        });
    }

    /**
     * Resume an agent
     */
    async resumeAgent(agentId) {
        return this.fetch(`/agents/${agentId}/resume`, {
            method: 'POST',
        });
    }

    /**
     * Get agent logs
     */
    async getAgentLogs(agentId, lines = 100) {
        return this.fetch(`/agents/${agentId}/logs?lines=${lines}`);
    }

    // ============================================
    // Workspace API
    // ============================================

    /**
     * Get workspace file tree
     */
    async getWorkspace(path = '') {
        const query = path ? `?path=${encodeURIComponent(path)}` : '';
        return this.fetch(`/workspace${query}`);
    }

    /**
     * Get file content
     */
    async getFile(path) {
        const query = `?path=${encodeURIComponent(path)}`;
        return this.fetch(`/workspace/file${query}`);
    }

    /**
     * Save file content
     */
    async saveFile(path, content) {
        return this.fetch('/workspace/file', {
            method: 'PUT',
            body: { path, content },
        });
    }

    /**
     * Create new file
     */
    async createFile(path) {
        return this.fetch('/workspace/file', {
            method: 'POST',
            body: { path },
        });
    }

    /**
     * Create new directory
     */
    async createDirectory(path) {
        return this.fetch('/workspace/directory', {
            method: 'POST',
            body: { path },
        });
    }

    /**
     * Delete file or directory
     */
    async deleteItem(path) {
        const query = `?path=${encodeURIComponent(path)}`;
        return this.fetch(`/workspace${query}`, {
            method: 'DELETE',
        });
    }

    /**
     * Rename file or directory
     */
    async renameItem(oldPath, newPath) {
        return this.fetch('/workspace/rename', {
            method: 'POST',
            body: { old_path: oldPath, new_path: newPath },
        });
    }

    /**
     * Search in workspace
     */
    async searchWorkspace(query, pattern = null) {
        const params = new URLSearchParams({ query });
        if (pattern) params.append('pattern', pattern);
        return this.fetch(`/workspace/search?${params.toString()}`);
    }

    // ============================================
    // Git API
    // ============================================

    /**
     * Get git status
     */
    async getGitStatus() {
        return this.fetch('/git/status');
    }

    /**
     * Get git branches
     */
    async getGitBranches() {
        return this.fetch('/git/branches');
    }

    /**
     * Get current branch
     */
    async getCurrentBranch() {
        return this.fetch('/git/branch');
    }

    /**
     * Switch branch
     */
    async switchBranch(branchName) {
        return this.fetch('/git/checkout', {
            method: 'POST',
            body: { branch: branchName },
        });
    }

    /**
     * Create new branch
     */
    async createBranch(branchName, from = null) {
        return this.fetch('/git/branch', {
            method: 'POST',
            body: { name: branchName, from },
        });
    }

    /**
     * Stage files
     */
    async stageFiles(files = []) {
        return this.fetch('/git/stage', {
            method: 'POST',
            body: { files },
        });
    }

    /**
     * Unstage files
     */
    async unstageFiles(files = []) {
        return this.fetch('/git/unstage', {
            method: 'POST',
            body: { files },
        });
    }

    /**
     * Commit changes
     */
    async commit(message, files = null) {
        return this.fetch('/git/commit', {
            method: 'POST',
            body: { message, files },
        });
    }

    /**
     * Push commits
     */
    async push(remote = 'origin', branch = null) {
        const body = { remote };
        if (branch) body.branch = branch;
        return this.fetch('/git/push', {
            method: 'POST',
            body,
        });
    }

    /**
     * Pull changes
     */
    async pull(remote = 'origin', branch = null) {
        const body = { remote };
        if (branch) body.branch = branch;
        return this.fetch('/git/pull', {
            method: 'POST',
            body,
        });
    }

    /**
     * Get commit log
     */
    async getGitLog(limit = 20, skip = 0) {
        return this.fetch(`/git/log?limit=${limit}&skip=${skip}`);
    }

    /**
     * Get git diff
     */
    async getGitDiff(path = null, staged = false) {
        const params = new URLSearchParams();
        if (path) params.append('path', path);
        if (staged) params.append('staged', 'true');
        return this.fetch(`/git/diff?${params.toString()}`);
    }

    // ============================================
    // Orchestrator API
    // ============================================

    /**
     * Get orchestrator status
     */
    async getOrchestratorStatus() {
        return this.fetch('/orchestrator/status');
    }

    /**
     * Get active workflows
     */
    async getWorkflows() {
        return this.fetch('/orchestrator/workflows');
    }

    /**
     * Get specific workflow
     */
    async getWorkflow(workflowId) {
        return this.fetch(`/orchestrator/workflows/${workflowId}`);
    }

    /**
     * Start a workflow
     */
    async startWorkflow(type, config = {}) {
        return this.fetch('/orchestrator/workflows', {
            method: 'POST',
            body: { type, config },
        });
    }

    /**
     * Stop a workflow
     */
    async stopWorkflow(workflowId) {
        return this.fetch(`/orchestrator/workflows/${workflowId}/stop`, {
            method: 'POST',
        });
    }

    /**
     * Get orchestrator history
     */
    async getOrchestratorHistory(limit = 50) {
        return this.fetch(`/orchestrator/history?limit=${limit}`);
    }

    // ============================================
    // Boss Chat API
    // ============================================

    /**
     * Send message to Boss
     */
    async sendBossChat(message, context = null) {
        return this.fetch('/boss/chat', {
            method: 'POST',
            body: { message, context },
        });
    }

    /**
     * Get Boss chat history
     */
    async getBossChatHistory(limit = 50) {
        return this.fetch(`/boss/history?limit=${limit}`);
    }

    /**
     * Clear Boss chat history
     */
    async clearBossChatHistory() {
        return this.fetch('/boss/history', {
            method: 'DELETE',
        });
    }

    /**
     * Get Boss status
     */
    async getBossStatus() {
        return this.fetch('/boss/status');
    }

    // ============================================
    // Settings API
    // ============================================

    /**
     * Get all settings
     */
    async getSettings() {
        return this.fetch('/settings');
    }

    /**
     * Get specific setting
     */
    async getSetting(key) {
        return this.fetch(`/settings/${key}`);
    }

    /**
     * Update settings
     */
    async updateSettings(settings) {
        return this.fetch('/settings', {
            method: 'PATCH',
            body: settings,
        });
    }

    /**
     * Reset settings to default
     */
    async resetSettings() {
        return this.fetch('/settings', {
            method: 'DELETE',
        });
    }

    // ============================================
    // System API
    // ============================================

    /**
     * Get system status
     */
    async getSystemStatus() {
        return this.fetch('/system/status');
    }

    /**
     * Get system stats
     */
    async getSystemStats() {
        return this.fetch('/system/stats');
    }

    /**
     * Get API version
     */
    async getVersion() {
        return this.fetch('/system/version');
    }

    /**
     * Health check
     */
    async healthCheck() {
        try {
            await this.fetch('/health');
            return true;
        } catch {
            return false;
        }
    }
}

/**
 * Custom API Error class
 */
class APIError extends Error {
    constructor(message, statusCode, data = {}) {
        super(message);
        this.name = 'APIError';
        this.statusCode = statusCode;
        this.data = data;
    }
}

/**
 * Server-Sent Events (SSE) Manager
 */
class SSEManager {
    constructor(baseUrl = '') {
        this.baseUrl = baseUrl;
        this.connections = new Map();
    }

    /**
     * Create SSE connection
     */
    connect(endpoint, onMessage, onError = null, onOpen = null) {
        const url = `${this.baseUrl}/api/v1${endpoint}`;
        const eventSource = new EventSource(url);

        eventSource.onopen = () => {
            console.log(`SSE connected: ${endpoint}`);
            if (onOpen) onOpen();
        };

        eventSource.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                onMessage(data);
            } catch (error) {
                console.error('Failed to parse SSE message:', error);
                onMessage(event.data);
            }
        };

        eventSource.onerror = (error) => {
            console.error(`SSE error: ${endpoint}`, error);
            if (onError) onError(error);
        };

        this.connections.set(endpoint, eventSource);
        return eventSource;
    }

    /**
     * Close SSE connection
     */
    disconnect(endpoint) {
        const connection = this.connections.get(endpoint);
        if (connection) {
            connection.close();
            this.connections.delete(endpoint);
            console.log(`SSE disconnected: ${endpoint}`);
        }
    }

    /**
     * Close all connections
     */
    disconnectAll() {
        this.connections.forEach((connection, endpoint) => {
            connection.close();
            console.log(`SSE disconnected: ${endpoint}`);
        });
        this.connections.clear();
    }

    /**
     * Connect to agent log stream
     */
    connectAgentLogs(agentId, onMessage, onError = null) {
        return this.connect(
            `/agents/${agentId}/logs/stream`,
            onMessage,
            onError
        );
    }

    /**
     * Connect to orchestrator events
     */
    connectOrchestratorEvents(onMessage, onError = null) {
        return this.connect(
            '/orchestrator/events',
            onMessage,
            onError
        );
    }

    /**
     * Connect to Boss chat stream
     */
    connectBossChatStream(onMessage, onError = null) {
        return this.connect(
            '/boss/chat/stream',
            onMessage,
            onError
        );
    }

    /**
     * Connect to system notifications
     */
    connectNotifications(onMessage, onError = null) {
        return this.connect(
            '/notifications',
            onMessage,
            onError
        );
    }
}

// Export for use in other modules
if (typeof module !== 'undefined' && module.exports) {
    module.exports = { APIClient, APIError, SSEManager };
}
