/**
 * Code-Coder WebUI - API Client
 * Handles all communication with the backend API
 */

class APIClient {
    constructor(baseUrl = '/api') {
        this.baseUrl = baseUrl;
        this.timeoutMs = 30000;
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

    setBaseUrl(baseUrl = '/api') {
        this.baseUrl = baseUrl || '/api';
    }

    setTimeout(timeoutMs = 30000) {
        const parsed = Number.parseInt(timeoutMs, 10);
        this.timeoutMs = Number.isFinite(parsed) && parsed > 0 ? parsed : 30000;
    }

    /**
     * Generic fetch wrapper with error handling
     */
    async fetch(endpoint, options = {}) {
        const url = this.buildUrl(endpoint);
        const controller = new AbortController();
        const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : this.timeoutMs;
        const timeoutHandle = timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null;
        const fetchOptions = {
            ...this.defaultOptions,
            ...options,
            signal: options.signal || controller.signal,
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
                    errorData.message || errorData.error || `HTTP ${response.status}: ${response.statusText}`,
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
            if (error?.name === 'AbortError') {
                throw new APIError(`Request timed out after ${timeoutMs}ms`, 0);
            }
            if (error instanceof APIError) {
                throw error;
            }
            throw new APIError(error.message || 'Network error', 0);
        } finally {
            if (timeoutHandle) {
                clearTimeout(timeoutHandle);
            }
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
            method: 'PUT',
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
     * Clone a git repository into a new project.
     */
    async cloneProject({ name, url, path, auth = null, set_active = true }) {
        const body = { name, url, path, set_active };
        if (auth) body.auth = auth;
        return this.fetch('/projects/clone', {
            method: 'POST',
            body,
        });
    }

    /**
     * Set active project
     */
    async setActiveProject(projectId) {
        return this.fetch(`/projects/${projectId}/switch`, {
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
     * Get the agent catalog.
     */
    async getAgentsCatalog() {
        return this.fetch('/agents/catalog');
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

    /**
     * Test a configured agent.
     */
    async testAgent(agentName) {
        return this.fetch(`/agents/${agentName}/test`, {
            method: 'POST',
        });
    }

    /**
     * Create or update an agent configuration.
     */
    async saveAgent(body) {
        return this.fetch('/agents', {
            method: 'POST',
            body,
        });
    }

    /**
     * Delete an agent configuration.
     */
    async deleteAgent(agentName) {
        return this.fetch(`/agents/${agentName}`, {
            method: 'DELETE',
        });
    }

    // ============================================
    // Workspace API
    // ============================================

    /**
     * Get workspace file tree
     * @param {string} path - Path to list (empty for root)
     * @param {string} projectId - Optional project ID
     */
    async getWorkspace(path = '', projectId = null) {
        const params = new URLSearchParams();
        if (path) params.append('path', path);
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.fetch(`/workspace${query}`);
    }

    /**
     * Get file content
     * @param {string} path - File path
     * @param {string} projectId - Optional project ID
     */
    async getFileContent(path, projectId = null) {
        const params = new URLSearchParams();
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.fetch(`/workspace/${encodeURIComponent(path)}/content${query}`);
    }

    /**
     * Save file content
     * @param {string} path - File path
     * @param {string} content - File content
     * @param {string} projectId - Optional project ID
     */
    async saveFile(path, content, projectId = null) {
        const params = new URLSearchParams();
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.fetch(`/workspace/${encodeURIComponent(path)}${query}`, {
            method: 'PUT',
            body: { content },
        });
    }

    /**
     * Create new file or directory
     * @param {string} path - Path for new item
     * @param {string} type - 'file' or 'directory'
     * @param {string} projectId - Optional project ID
     */
    async createFileOrDirectory(path, type = 'file', projectId = null) {
        const params = new URLSearchParams();
        params.append('type', type);
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.fetch(`/workspace/${encodeURIComponent(path)}${query}`, {
            method: 'POST',
        });
    }

    /**
     * Delete file or directory
     * @param {string} path - Path to delete
     * @param {boolean} recursive - Delete directories recursively
     * @param {string} projectId - Optional project ID
     */
    async deleteItem(path, recursive = false, projectId = null) {
        const params = new URLSearchParams();
        if (recursive) params.append('recursive', 'true');
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.fetch(`/workspace/${encodeURIComponent(path)}${query}`, {
            method: 'DELETE',
        });
    }

    /**
     * Rename file or directory
     * @param {string} oldPath - Current path
     * @param {string} newPath - New path
     * @param {string} projectId - Optional project ID
     */
    async renameItem(oldPath, newPath, projectId = null) {
        const body = { old_path: oldPath, new_path: newPath };
        if (projectId) body.project = projectId;
        return this.fetch('/workspace/rename', {
            method: 'POST',
            body,
        });
    }

    /**
     * Upload file
     * @param {string} path - Target directory or file path
     * @param {File} file - File to upload
     * @param {string} projectId - Optional project ID
     */
    async uploadFile(path, file, projectId = null) {
        const params = new URLSearchParams();
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        
        const formData = new FormData();
        formData.append('file', file);
        
        const url = this.buildUrl(`/workspace/${encodeURIComponent(path)}/upload${query}`);
        
        const response = await fetch(url, {
            method: 'POST',
            body: formData,
        });
        
        if (!response.ok) {
            const errorData = await response.json().catch(() => ({}));
            throw new APIError(
                errorData.message || `HTTP ${response.status}: ${response.statusText}`,
                response.status,
                errorData
            );
        }
        
        return await response.json();
    }

    /**
     * Download file
     * @param {string} path - File path
     * @param {boolean} asAttachment - Force download as attachment
     * @param {string} projectId - Optional project ID
     */
    async downloadFile(path, asAttachment = true, projectId = null) {
        const params = new URLSearchParams();
        if (asAttachment) params.append('as_attachment', 'true');
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        
        const url = this.buildUrl(`/workspace/${encodeURIComponent(path)}/download${query}`);
        
        // Create temporary link for download
        const link = document.createElement('a');
        link.href = url;
        link.download = path.split('/').pop();
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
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
    async createBranch(branchName, from = null, checkout = false) {
        return this.fetch('/git/branch', {
            method: 'POST',
            body: { name: branchName, from, checkout },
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

    /**
     * List git stashes.
     */
    async getGitStashes(limit = 20) {
        return this.fetch(`/git/stash?limit=${limit}`);
    }

    /**
     * Show a git stash.
     */
    async showGitStash(ref = 'stash@{0}') {
        return this.fetch(`/git/stash/show?ref=${encodeURIComponent(ref)}`);
    }

    /**
     * Apply a git stash.
     */
    async applyGitStash(ref = 'stash@{0}', drop = false) {
        return this.fetch('/git/stash/apply', {
            method: 'POST',
            body: { ref, drop },
        });
    }

    /**
     * Drop a git stash.
     */
    async dropGitStash(ref) {
        return this.fetch('/git/stash/drop', {
            method: 'POST',
            body: { ref },
        });
    }

    // ============================================
    // Update Maintenance Stashes API (works on code-coder repo, not project)
    // ============================================

    /**
     * Apply an update stash (in code-coder repo, not project).
     */
    async applyUpdateStash(stashRef, deleteAfter = false) {
        return this.fetch('/updates/maintenance/stashes/apply', {
            method: 'POST',
            body: { stash_ref: stashRef, delete_after: deleteAfter },
        });
    }

    /**
     * Delete an update stash (in code-coder repo, not project).
     */
    async deleteUpdateStash(stashRef) {
        return this.fetch('/updates/maintenance/stashes/delete', {
            method: 'POST',
            body: { stash_ref: stashRef },
        });
    }

    // ============================================
    // Orchestrator API
    // ============================================

    /**
     * Get orchestrator status
     */
    async getOrchestratorStatus(projectId = null) {
        const params = new URLSearchParams();
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.fetch(`/orchestrator/status${query}`);
    }

    /**
     * Start orchestrator run for a project
     */
    async startOrchestrator(projectId, args = []) {
        return this.fetch(`/orchestrator/run?project=${projectId}`, {
            method: 'POST',
            body: { args },
        });
    }

    /**
     * Pause orchestrator run
     */
    async pauseOrchestrator(projectId) {
        return this.fetch(`/orchestrator/pause?project=${projectId}`, {
            method: 'POST',
        });
    }

    /**
     * Resume orchestrator run
     */
    async resumeOrchestrator(projectId) {
        return this.fetch(`/orchestrator/resume?project=${projectId}`, {
            method: 'POST',
        });
    }

    /**
     * Stop orchestrator run
     */
    async stopOrchestrator(projectId, force = false) {
        const params = new URLSearchParams({ project: projectId });
        if (force) params.append('force', 'true');
        return this.fetch(`/orchestrator/stop?${params.toString()}`, {
            method: 'POST',
        });
    }

    /**
     * Get orchestrator logs
     */
    async getOrchestratorLogs(projectId = null, lines = 100) {
        const params = new URLSearchParams();
        if (projectId) params.append('project', projectId);
        params.append('lines', lines.toString());
        return this.fetch(`/orchestrator/logs?${params.toString()}`);
    }

    /**
     * Get orchestrator run history
     */
    async getOrchestratorHistory(projectId, limit = 10) {
        return this.fetch(`/orchestrator/history?project=${projectId}&limit=${limit}`);
    }

    /**
     * @deprecated Use startOrchestrator instead
     */
    async getWorkflows() {
        return this.fetch('/orchestrator/workflows');
    }

    /**
     * @deprecated Use startOrchestrator instead
     */
    async getWorkflow(workflowId) {
        return this.fetch(`/orchestrator/workflows/${workflowId}`);
    }

    /**
     * @deprecated Use startOrchestrator instead
     */
    async startWorkflow(type, config = {}) {
        return this.fetch('/orchestrator/workflows', {
            method: 'POST',
            body: { type, config },
        });
    }

    /**
     * @deprecated Use stopOrchestrator instead
     */
    async stopWorkflow(workflowId) {
        return this.fetch(`/orchestrator/workflows/${workflowId}/stop`, {
            method: 'POST',
        });
    }

    // ============================================
    // Boss Chat API
    // ============================================

    /**
     * Get Boss chat history for a project
     */
    async getBossChatHistory(projectId, limit = 50) {
        return this.fetch(`/boss-chat?project=${projectId}&limit=${limit}`);
    }

    /**
     * Send message to Boss (non-streaming)
     */
    async sendBossChatMessage(projectId, message) {
        return this.fetch(`/boss-chat/message?project=${projectId}`, {
            method: 'POST',
            body: { message },
        });
    }

    /**
     * Clear Boss chat history for a project
     */
    async clearBossChatHistory(projectId) {
        return this.fetch(`/boss-chat/clear?project=${projectId}`, {
            method: 'POST',
        });
    }

    /**
     * Get Boss chat status for a project
     */
    async getBossChatStatus(projectId) {
        return this.fetch(`/boss-chat/status?project=${projectId}`);
    }

    /**
     * Connect to Boss chat stream
     */
    connectBossChatStream(projectId, message = null, onMessage, onError = null) {
        const params = new URLSearchParams({ project: projectId });
        if (message) params.append('message', message);
        return this.connect(
            `/boss-chat/stream?${params.toString()}`,
            onMessage,
            onError
        );
    }

    /**
     * @deprecated Use sendBossChatMessage with project parameter
     */
    async sendBossChat(message, context = null) {
        return this.fetch('/boss/chat', {
            method: 'POST',
            body: { message, context },
        });
    }

    /**
     * @deprecated Use clearBossChatHistory with project parameter
     */
    async clearBossChatHistoryLegacy() {
        return this.fetch('/boss/history', {
            method: 'DELETE',
        });
    }

    /**
     * @deprecated Use getBossChatStatus with project parameter
     */
    async getBossStatus() {
        return this.fetch('/boss/status');
    }

    /**
     * Send message to Boss using async job mode
     */
    async sendBossChatMessageAsync(projectId, message) {
        return this.fetch(`/boss-chat/jobs?project=${projectId}`, {
            method: 'POST',
            body: { message },
        });
    }

    /**
     * Get async job status for Boss chat
     */
    async getBossChatJobStatus(projectId, jobId) {
        return this.fetch(`/boss-chat/jobs/${jobId}?project=${projectId}`);
    }

    /**
     * Cancel an async Boss chat job
     */
    async cancelBossChatJob(projectId, jobId) {
        return this.fetch(`/boss-chat/jobs/${jobId}/cancel?project=${projectId}`, {
            method: 'POST',
        });
    }

    /**
     * Cancel current Boss chat generation
     */
    async cancelBossChatGeneration(projectId) {
        return this.fetch(`/boss-chat/cancel?project=${projectId}`, {
            method: 'POST',
        });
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

    // ============================================
    // Roles API
    // ============================================

    /**
     * Get all roles and their assignments.
     */
    async getRoles() {
        return this.fetch('/roles');
    }

    /**
     * Assign or unassign an agent for a role.
     */
    async assignRole(role, agent = '') {
        return this.fetch(`/roles/${role}`, {
            method: 'PUT',
            body: { agent },
        });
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
    // Control Center API
    // ============================================

    async getControlCenterStatus() {
        return this.fetch('/control-center/status');
    }

    async getControlCenterCatalog() {
        return this.fetch('/control-center/catalog');
    }

    async setupControlCenter(payload) {
        return this.fetch('/control-center/setup', {
            method: 'POST',
            body: payload,
        });
    }

    async syncControlCenter() {
        return this.fetch('/control-center/sync', {
            method: 'POST',
        });
    }

    async deleteControlCenterAgent(agentId) {
        return this.fetch(`/control-center/agents/${agentId}`, {
            method: 'DELETE',
        });
    }

    async deleteControlCenterSubscription(subscriptionId) {
        return this.fetch(`/control-center/subscriptions/${subscriptionId}`, {
            method: 'DELETE',
        });
    }

    async deleteControlCenterProvider(providerId) {
        return this.fetch(`/control-center/providers/${providerId}`, {
            method: 'DELETE',
        });
    }

    async resetControlCenter() {
        return this.fetch('/control-center/reset', {
            method: 'POST',
            body: { confirm: true },
        });
    }

    async startControlCenterOAuth(providerId) {
        return this.fetch('/control-center/oauth/start', {
            method: 'POST',
            body: { provider_id: providerId },
        });
    }

    async getControlCenterOAuthSession(sessionId) {
        return this.fetch(`/control-center/oauth/${sessionId}`);
    }

    async sendControlCenterOAuthInput(sessionId, text) {
        return this.fetch(`/control-center/oauth/${sessionId}/input`, {
            method: 'POST',
            body: { text },
        });
    }

    async verifyControlCenterOAuth(sessionId) {
        return this.fetch(`/control-center/oauth/${sessionId}/verify`, {
            method: 'POST',
        });
    }

    async cancelControlCenterOAuth(sessionId) {
        return this.fetch(`/control-center/oauth/${sessionId}`, {
            method: 'DELETE',
        });
    }

    /**
     * Submit OAuth token directly (simplified flow for Claude/Anthropic)
     * @param {string} providerId - Provider ID (e.g., 'anthropic')
     * @param {string} token - OAuth token from browser
     */
    async submitControlCenterOAuthToken(providerId, token) {
        return this.fetch('/control-center/oauth/token', {
            method: 'POST',
            body: { provider_id: providerId, token },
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
     * Get dashboard overview data.
     */
    async getDashboard() {
        return this.fetch('/dashboard');
    }

    /**
     * Get dashboard metrics.
     */
    async getDashboardMetrics() {
        return this.fetch('/dashboard/metrics');
    }

    /**
     * Get system information.
     */
    async getSystemInfo() {
        return this.fetch('/system/info');
    }

    /**
     * Get current system configuration.
     */
    async getSystemConfig() {
        return this.fetch('/system/config');
    }

    /**
     * Get recent system logs as JSON.
     */
    async getSystemLogs(lines = 50) {
        return this.fetch(`/system/logs/json?lines=${lines}`);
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

    // ============================================
    // Updates API
    // ============================================

    /**
     * Check for code-coder updates
     */
    async checkCodeCoderUpdates() {
        return this.fetch('/updates/check');
    }

    /**
     * Get update maintenance metadata.
     */
    async getUpdateMaintenance() {
        return this.fetch('/updates/maintenance');
    }

    /**
     * Run conservative maintenance cleanup tasks.
     */
    async cleanupUpdateMaintenance(options = {}) {
        return this.fetch('/updates/maintenance/cleanup', {
            method: 'POST',
            body: options,
        });
    }

    /**
     * Roll back to the last recorded update baseline.
     */
    async rollbackLastUpdate() {
        return this.fetch('/updates/rollback', {
            method: 'POST',
        });
    }

    /**
     * Install code-coder update (returns SSE stream)
     * Use connect() for streaming response
     */
    async installCodeCoderUpdate(method = 'auto', force = false) {
        return this.fetch('/updates/install', {
            method: 'POST',
            body: { method, force },
        });
    }

    /**
     * Check agent updates/status
     */
    async checkAgentUpdates() {
        return this.fetch('/updates/agents');
    }

    /**
     * Install agent update (returns SSE stream)
     * Use connect() for streaming response
     */
    async installAgentUpdate(agentName) {
        return this.fetch('/updates/agents/install', {
            method: 'POST',
            body: { agent: agentName },
        });
    }

    /**
     * Check WebUI status
     */
    async checkWebUIStatus() {
        return this.fetch('/updates/webui');
    }

    /**
     * Restart the WebUI service.
     */
    async restartWebUI() {
        return this.fetch('/updates/restart', {
            method: 'POST',
        });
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
        const url = `${this.baseUrl}${endpoint}`;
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
     * Connect to orchestrator log stream
     */
    connectOrchestratorLogs(projectId = null, onMessage, onError = null) {
        const params = new URLSearchParams();
        if (projectId) params.append('project', projectId);
        const query = params.toString() ? `?${params.toString()}` : '';
        return this.connect(
            `/orchestrator/logs/stream${query}`,
            onMessage,
            onError
        );
    }

    /**
     * Connect to Boss chat stream
     */
    connectBossChatStream(onMessage, onError = null) {
        return this.connect(
            '/api/boss-chat/stream',
            onMessage,
            onError
        );
    }

    /**
     * Connect to system notifications
     */
    connectNotifications(onMessage, onError = null) {
        return this.connect(
            '/api/notifications',
            onMessage,
            onError
        );
    }
}

// Export for use in other modules
if (typeof module !== 'undefined' && module.exports) {
    module.exports = { APIClient, APIError, SSEManager };
}
