/**
 * Code-Coder WebUI - Boss Chat Module
 * Handles Boss chat interface, messaging, streaming responses, and async job mode
 */

class BossChatManager {
    constructor() {
        this.currentProject = null;
        this.messages = [];
        this.isStreaming = false;
        this.sseConnection = null;
        this.messageIdCounter = 0;
        this.pendingResponseId = null;
        this.generationInfo = null;
        this.statusRefreshTimer = null;
        this.currentJobId = null;
        this.jobPollTimer = null;

        // Configuration
        this.config = {
            useAsyncMode: false,  // Enable for long-running operations
            jobPollInterval: 2000,  // Poll interval for async jobs (ms)
            statusRefreshInterval: 3000,  // Status refresh interval (ms)
        };

        // Initialize when DOM is ready
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', () => this.init());
        } else {
            this.init();
        }
    }

    /**
     * Initialize the Boss chat manager
     */
    init() {
        this.setupEventListeners();
        this.setupChatInterface();
        this.createCancelButton();
    }

    /**
     * Setup event listeners
     */
    setupEventListeners() {
        // Project change
        document.addEventListener('projectChanged', (e) => {
            this.setProject(e.detail.projectId);
        });

        // Send message
        const sendBtn = document.getElementById('boss-chat-send');
        const input = document.getElementById('boss-chat-input');

        if (sendBtn) {
            sendBtn.addEventListener('click', () => this.sendMessage());
        }

        if (input) {
            input.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    this.sendMessage();
                }
            });

            // Auto-resize textarea
            input.addEventListener('input', () => {
                this.autoResizeTextarea(input);
            });
        }

        // Clear chat
        const clearBtn = document.getElementById('boss-chat-clear');
        if (clearBtn) {
            clearBtn.addEventListener('click', () => this.clearChat());
        }
    }

    /**
     * Setup chat interface
     */
    setupChatInterface() {
        this.messagesContainer = document.getElementById('boss-chat-messages');
        this.inputField = document.getElementById('boss-chat-input');
        this.sendButton = document.getElementById('boss-chat-send');
        this.projectLabel = document.getElementById('boss-chat-project');
    }

    /**
     * Create cancel button (hidden by default)
     */
    createCancelButton() {
        const inputContainer = document.querySelector('.chat-input-container');
        if (!inputContainer) return;

        this.cancelButton = document.createElement('button');
        this.cancelButton.className = 'btn btn-danger';
        this.cancelButton.id = 'boss-chat-cancel';
        this.cancelButton.innerHTML = '<i class="fas fa-stop"></i>';
        this.cancelButton.title = 'Cancel generation';
        this.cancelButton.style.display = 'none';
        this.cancelButton.addEventListener('click', () => this.cancelGeneration());

        inputContainer.appendChild(this.cancelButton);
    }

    /**
     * Set the current project
     */
    setProject(projectId) {
        this.closeSSE();
        this.stopJobPolling();
        this.setStreaming(false);
        this.currentProject = projectId;
        this.generationInfo = null;
        this.currentJobId = null;

        // Update project label
        if (this.projectLabel) {
            if (projectId) {
                const project = window.AppState?.projects?.find(p => p.id === projectId);
                this.projectLabel.textContent = project ? `${t('bossChat.chatPrefix', 'Chat')}: ${project.name}` : t('bossChat.noProjectSelected', 'No project selected');
            } else {
                this.projectLabel.textContent = t('bossChat.noProjectSelected', 'No project selected');
            }
        }

        // Clear and reload messages
        this.clearMessages();
        if (projectId) {
            this.loadChatHistory();
            this.refreshStatus();
        }
    }

    /**
     * Load chat history from server
     */
    async loadChatHistory() {
        if (!this.currentProject) return;

        try {
            const result = await AppState.api.getBossChatHistory(this.currentProject);

            if (result.success && result.data && result.data.messages) {
                this.messages = result.data.messages;
                this.renderMessages();
            }
        } catch (error) {
            console.error('Failed to load chat history:', error);
            Notifications?.error(error.message || t('bossChat.failedSend', 'Failed to send message'));
        }
    }

    async refreshStatus() {
        if (!this.currentProject) return;

        try {
            const result = await AppState.api.getBossChatStatus(this.currentProject);
            if (result.success && result.data) {
                this.generationInfo = result.data;
                this.currentJobId = result.data.currentJobId;

                // If there's an active job, start polling
                if (this.currentJobId && result.data.isGenerating) {
                    this.startJobPolling();
                }

                this.updateProjectLabel();
            }
        } catch (error) {
            console.error('Failed to load boss chat status:', error);
        }
    }

    updateProjectLabel() {
        if (!this.projectLabel) return;
        if (!this.currentProject) {
            this.projectLabel.textContent = t('bossChat.noProjectSelected', 'No project selected');
            return;
        }

        const project = window.AppState?.projects?.find(p => p.id === this.currentProject);
        const projectName = project ? project.name : this.currentProject;
        const bossAgent = this.generationInfo?.bossAgent || 'boss';
        const elapsedMs = this.generationInfo?.elapsedGenerationMs || 0;

        let statusText;
        if (this.isStreaming) {
            if (this.currentJobId) {
                statusText = t('bossChat.processingVia', 'Processing via {agent} (async)...', { agent: bossAgent });
            } else if (elapsedMs > 0) {
                statusText = t('bossChat.respondingTimed', 'Responding {duration} via {agent}...', { duration: this.formatDurationMs(elapsedMs), agent: bossAgent });
            } else {
                statusText = t('bossChat.respondingVia', 'Responding with {agent}...', { agent: bossAgent });
            }
        } else if (this.generationInfo?.lastGenerationDurationMs) {
            statusText = t('bossChat.lastReply', 'Last reply {duration} via {agent}', { duration: this.formatDurationMs(this.generationInfo.lastGenerationDurationMs), agent: bossAgent });
        } else {
            statusText = t('bossChat.readyVia', 'Ready via {agent}', { agent: bossAgent });
        }

        this.projectLabel.textContent = `${projectName} • ${statusText}`;
    }

    /**
     * Send a message to Boss
     */
    async sendMessage() {
        if (!this.currentProject) {
            Notifications?.error(t('bossChat.pleaseSelectProject', 'Please select a project first'));
            return;
        }

        if (!this.inputField) return;

        const message = this.inputField.value.trim();
        if (!message || this.isStreaming) return;

        // Add user message to UI
        this.addMessage({
            role: 'user',
            content: message,
            timestamp: Date.now() / 1000,
        });

        // Clear input
        this.inputField.value = '';
        this.autoResizeTextarea(this.inputField);

        // Send message
        try {
            if (this.config.useAsyncMode) {
                await this.sendMessageAsync(message);
            } else if (typeof EventSource !== 'undefined') {
                this.sendMessageStreaming(message);
            } else {
                this.sendMessageRegular(message);
            }
        } catch (error) {
            console.error('Failed to send message:', error);
            Notifications?.error(t('bossChat.failedSend', 'Failed to send message'));
            this.setStreaming(false);
        }
    }

    /**
     * Send message using async job mode
     */
    async sendMessageAsync(message) {
        try {
            const result = await AppState.api.sendBossChatMessageAsync(this.currentProject, message);

            if (result.success && result.data?.jobId) {
                this.currentJobId = result.data.jobId;
                this.setStreaming(true);

                // Create placeholder for assistant response
                const responseId = `msg-${++this.messageIdCounter}`;
                this.pendingResponseId = responseId;
                this.addMessage({
                    id: responseId,
                    role: 'assistant',
                    content: `<i class="fas fa-circle-notch fa-spin"></i> ${t('bossChat.processing', 'Processing...')}`,
                    timestamp: Date.now() / 1000,
                    isStreaming: true,
                });

                // Start polling for job status
                this.startJobPolling();
            } else {
                throw new Error(result.error || t('bossChat.failedSend', 'Failed to send message'));
            }
        } catch (error) {
            console.error('Async send failed:', error);
            Notifications?.error(error.message || t('bossChat.failedSend', 'Failed to send message'));
            this.setStreaming(false);
        }
    }

    /**
     * Start polling for async job status
     */
    startJobPolling() {
        this.stopJobPolling();
        this.refreshStatus();

        this.jobPollTimer = window.setInterval(async () => {
            if (!this.currentJobId || !this.currentProject) {
                this.stopJobPolling();
                return;
            }

            try {
                const result = await AppState.api.getBossChatJobStatus(this.currentProject, this.currentJobId);

                if (result.success && result.data) {
                    const job = result.data;

                    switch (job.status) {
                        case 'completed':
                            this.handleAsyncJobComplete(job);
                            break;
                        case 'failed':
                            this.handleAsyncJobError(job.error || 'Job failed');
                            break;
                        case 'cancelled':
                            this.handleAsyncJobCancelled();
                            break;
                        case 'running':
                            // Update status to show progress
                            this.updateProjectLabel();
                            break;
                    }
                }
            } catch (error) {
                console.error('Job polling failed:', error);
            }
        }, this.config.jobPollInterval);
    }

    /**
     * Stop polling for job status
     */
    stopJobPolling() {
        if (this.jobPollTimer) {
            window.clearInterval(this.jobPollTimer);
            this.jobPollTimer = null;
        }
    }

    /**
     * Handle async job completion
     */
    handleAsyncJobComplete(job) {
        this.stopJobPolling();

        if (this.pendingResponseId && job.result?.message) {
            this.updateMessage(this.pendingResponseId, {
                content: job.result.message.content,
                isStreaming: false,
                timestamp: job.result.message.timestamp,
            });
        }

        this.pendingResponseId = null;
        this.setStreaming(false);
        this.currentJobId = null;
        Notifications?.success(t('bossChat.responseReceived', 'Response received in {duration}', { duration: this.formatDurationMs(job.durationMs) }));
    }

    /**
     * Handle async job error
     */
    handleAsyncJobError(error) {
        this.stopJobPolling();

        if (this.pendingResponseId) {
            this.updateMessage(this.pendingResponseId, {
                content: `\n\n[Error: ${error}]`,
                isStreaming: false,
            });
        }

        this.pendingResponseId = null;
        this.setStreaming(false);
        this.currentJobId = null;
        Notifications?.error(error);
    }

    /**
     * Handle async job cancellation
     */
    handleAsyncJobCancelled() {
        this.stopJobPolling();

        if (this.pendingResponseId) {
            this.updateMessage(this.pendingResponseId, {
                content: `\n\n${t('bossChat.cancelledTag', '[Cancelled]')}`,
                isStreaming: false,
            });
        }

        this.pendingResponseId = null;
        this.setStreaming(false);
        this.currentJobId = null;
        Notifications?.info(t('bossChat.cancelled', 'Generation cancelled'));
    }

    /**
     * Cancel current generation
     */
    async cancelGeneration() {
        if (!this.currentProject) return;

        try {
            // If we have an async job, cancel it
            if (this.currentJobId) {
                const result = await AppState.api.cancelBossChatJob(this.currentProject, this.currentJobId);
                if (result.success) {
                    this.handleAsyncJobCancelled();
                }
            } else {
                // Cancel regular generation
                const result = await AppState.api.cancelBossChatGeneration(this.currentProject);
                if (result.success) {
                    this.closeSSE();
                    if (this.pendingResponseId) {
                        this.updateMessage(this.pendingResponseId, {
                            content: `\n\n${t('bossChat.cancelledTag', '[Cancelled]')}`,
                            isStreaming: false,
                        });
                    }
                    this.setStreaming(false);
                    Notifications?.info(t('bossChat.cancelled', 'Generation cancelled'));
                }
            }
        } catch (error) {
            console.error('Cancel failed:', error);
            Notifications?.error(t('bossChat.failedCancel', 'Failed to cancel generation'));
        }
    }

    /**
     * Send message using SSE streaming
     */
    sendMessageStreaming(message) {
        if (this.sseConnection) {
            this.sseConnection.close();
        }

        this.setStreaming(true);
        this.startStatusRefresh();

        // Create placeholder for assistant response
        const responseId = `msg-${++this.messageIdCounter}`;
        this.pendingResponseId = responseId;
        this.addMessage({
            id: responseId,
            role: 'assistant',
            content: '',
            timestamp: Date.now() / 1000,
            isStreaming: true,
        });

        const params = new URLSearchParams({
            project: this.currentProject,
            message: message,
        });

        const url = `/api/boss-chat/stream?${params.toString()}`;
        this.sseConnection = new EventSource(url);

        let fullContent = '';

        this.sseConnection.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);

                switch (data.type) {
                    case 'user_message':
                    case 'started':
                    case 'heartbeat':
                        break;

                    case 'chunk':
                        // Response chunk
                        fullContent += data.content;
                        this.updateMessage(responseId, {
                            content: fullContent,
                            isStreaming: true,
                        });
                        break;

                    case 'complete':
                        // Response complete
                        this.updateMessage(responseId, {
                            content: data.message?.content || fullContent,
                            isStreaming: false,
                            timestamp: data.message?.timestamp,
                        });
                        this.pendingResponseId = null;
                        this.setStreaming(false);
                        this.refreshStatus();
                        this.closeSSE();
                        break;

                    case 'error':
                        // Error occurred - use formatted error message
                        console.error('Chat error:', data.message);
                        this.updateMessage(responseId, {
                            content: fullContent + `\n\n[Error: ${data.message}]`,
                            isStreaming: false,
                        });
                        this.pendingResponseId = null;
                        this.setStreaming(false);
                        this.refreshStatus();
                        this.closeSSE();

                        // Show toast notification for errors
                        if (data.errorCode && data.errorCode !== 'CANCELLED') {
                            Notifications?.error(data.message);
                        }
                        break;

                    default:
                        if (event.data === '[DONE]') {
                            this.pendingResponseId = null;
                            this.setStreaming(false);
                            this.closeSSE();
                        }
                }
            } catch (error) {
                // Handle non-JSON messages
                if (event.data === '[DONE]') {
                    this.pendingResponseId = null;
                    this.setStreaming(false);
                    this.closeSSE();
                }
            }
        };

        this.sseConnection.onerror = (error) => {
            console.error('SSE error:', error);
            this.updateMessage(responseId, {
                content: `${fullContent}\n\n[${t('bossChat.connectionError', 'Connection error. Please try again.')}]`,
                isStreaming: false,
            });
            this.pendingResponseId = null;
            this.setStreaming(false);
            this.refreshStatus();
            this.closeSSE();
            Notifications?.error(t('bossChat.connectionError', 'Connection error. Please try again.'));
        };
    }

    /**
     * Send message using regular POST request
     */
    async sendMessageRegular(message) {
        this.setStreaming(true);
        this.startStatusRefresh();

        // Show loading indicator
        const loadingId = `msg-${++this.messageIdCounter}`;
        this.addMessage({
            id: loadingId,
            role: 'assistant',
            content: `<i class="fas fa-circle-notch fa-spin"></i> ${t('bossChat.thinking', 'Thinking...')}`,
            timestamp: Date.now() / 1000,
            isStreaming: true,
        });

        try {
            const result = await AppState.api.sendBossChatMessage(this.currentProject, message);

            // Remove loading message
            this.removeMessage(loadingId);

            if (result.success && result.data) {
                this.addMessage({
                    id: result.data.message?.id,
                    role: 'assistant',
                    content: result.data.message?.content || t('bossChat.noResponse', 'No response'),
                    timestamp: result.data.message?.timestamp || Date.now() / 1000,
                });
            } else {
                // Handle error with formatted message
                const errorMsg = result.error || t('bossChat.failedResponse', 'Failed to get response');
                this.addMessage({
                    role: 'assistant',
                    content: `Error: ${errorMsg}`,
                    timestamp: Date.now() / 1000,
                });
                Notifications?.error(errorMsg);
            }
        } catch (error) {
            console.error('Failed to send message:', error);
            this.removeMessage(loadingId);
            this.addMessage({
                role: 'assistant',
                content: t('bossChat.genericError', 'Sorry, I encountered an error. Please try again.'),
                timestamp: Date.now() / 1000,
            });
            Notifications?.error(error.message || t('bossChat.failedSend', 'Failed to send message'));
        } finally {
            this.setStreaming(false);
        }
    }

    /**
     * Close SSE connection
     */
    closeSSE() {
        if (this.sseConnection) {
            this.sseConnection.close();
            this.sseConnection = null;
        }
    }

    /**
     * Set streaming state
     */
    setStreaming(isStreaming) {
        this.isStreaming = isStreaming;

        // Update send button
        if (this.sendButton) {
            this.sendButton.disabled = isStreaming;
            this.sendButton.innerHTML = isStreaming
                ? '<i class="fas fa-spinner fa-spin"></i>'
                : '<i class="fas fa-paper-plane"></i>';
        }

        // Update input field
        if (this.inputField) {
            this.inputField.disabled = isStreaming;
        }

        // Toggle cancel button
        if (this.cancelButton) {
            this.cancelButton.style.display = isStreaming ? 'inline-flex' : 'none';
        }

        if (!isStreaming) {
            this.pendingResponseId = null;
            this.stopStatusRefresh();
        }
        this.updateProjectLabel();
    }

    startStatusRefresh() {
        this.stopStatusRefresh();
        this.refreshStatus();
        this.statusRefreshTimer = window.setInterval(() => {
            if (!this.currentProject || !this.isStreaming) {
                this.stopStatusRefresh();
                return;
            }
            this.refreshStatus();
        }, this.config.statusRefreshInterval);
    }

    stopStatusRefresh() {
        if (this.statusRefreshTimer) {
            window.clearInterval(this.statusRefreshTimer);
            this.statusRefreshTimer = null;
        }
    }

    formatDurationMs(durationMs) {
        if (!durationMs || durationMs < 1000) {
            return `${durationMs || 0}ms`;
        }
        const seconds = durationMs / 1000;
        return seconds >= 10 ? `${seconds.toFixed(0)}s` : `${seconds.toFixed(1)}s`;
    }

    /**
     * Add a message to the UI
     */
    addMessage(message) {
        if (!this.messagesContainer) return;

        // Add to local array
        this.messages.push(message);

        // Create message element
        const msgEl = this.createMessageElement(message);
        this.messagesContainer.appendChild(msgEl);

        // Scroll to bottom
        this.scrollToBottom();

        return message.id;
    }

    /**
     * Update an existing message
     */
    updateMessage(id, updates) {
        const msg = this.messages.find(m => m.id === id);
        if (msg) {
            Object.assign(msg, updates);
            this.renderMessage(msg);
        }
    }

    /**
     * Remove a message
     */
    removeMessage(id) {
        const index = this.messages.findIndex(m => m.id === id);
        if (index !== -1) {
            this.messages.splice(index, 1);
            const el = document.getElementById(id);
            if (el) el.remove();
        }
    }

    /**
     * Create a message DOM element
     */
    createMessageElement(message) {
        const isUser = message.role === 'user';
        const id = message.id || `msg-${++this.messageIdCounter}`;

        const el = document.createElement('div');
        el.id = id;
        el.className = `chat-message ${isUser ? 'user' : 'assistant'}`;

        const avatar = isUser ? 'user' : 'robot';
        const author = isUser ? t('bossChat.you', 'You') : t('bossChat.boss', 'Boss');
        const time = this.formatTime(message.timestamp);
        const content = message.isStreaming
            ? message.content || '<span class="typing-indicator">...</span>'
            : this.formatContent(message.content);

        el.innerHTML = `
            <div class="message-avatar">
                <i class="fas fa-${avatar}"></i>
            </div>
            <div class="message-content">
                <div class="message-header">
                    <span class="message-author">${author}</span>
                    <span class="message-time">${time}</span>
                </div>
                <div class="message-text">${content}</div>
            </div>
        `;

        return el;
    }

    /**
     * Render a single message
     */
    renderMessage(message) {
        const el = document.getElementById(message.id);
        if (el) {
            const contentEl = el.querySelector('.message-text');
            if (contentEl) {
                contentEl.innerHTML = message.isStreaming
                    ? message.content || '<span class="typing-indicator">...</span>'
                    : this.formatContent(message.content);
            }
        }
        this.scrollToBottom();
    }

    /**
     * Render all messages
     */
    renderMessages() {
        if (!this.messagesContainer) return;

        this.messagesContainer.innerHTML = '';
        this.messages.forEach(msg => {
            const el = this.createMessageElement(msg);
            this.messagesContainer.appendChild(el);
        });
        this.scrollToBottom();
    }

    /**
     * Format message content (handle markdown, code blocks, etc.)
     */
    formatContent(content) {
        if (!content) return '';

        // Escape HTML
        let formatted = this.escapeHtml(content);

        // Code blocks
        formatted = formatted.replace(/```(\w+)?\n([\s\S]*?)```/g, (match, lang, code) => {
            return `<pre class="code-block${lang ? ` language-${lang}` : ''}"><code>${code}</code></pre>`;
        });

        // Inline code
        formatted = formatted.replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');

        // Bold
        formatted = formatted.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

        // Italic
        formatted = formatted.replace(/\*([^*]+)\*/g, '<em>$1</em>');

        // Line breaks
        formatted = formatted.replace(/\n/g, '<br>');

        return formatted;
    }

    /**
     * Clear all messages
     */
    clearMessages() {
        this.messages = [];
        if (this.messagesContainer) {
            this.messagesContainer.innerHTML = '';
        }
    }

    /**
     * Clear chat (with server request)
     */
    async clearChat() {
        if (!this.currentProject) return;

        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm(t('bossChat.clearConfirm', 'Are you sure you want to clear all chat history?'), {
                title: t('bossChat.clearTitle', 'Clear Chat History'),
                confirmText: t('bossChat.clearChat', 'Clear'),
                isDanger: true,
              })
            : confirm('Clear all chat history?');
        if (!confirmed) return;

        try {
            const result = await AppState.api.clearBossChatHistory(this.currentProject);

            if (result.success) {
                this.clearMessages();
                Notifications?.success(t('bossChat.clearSuccess', 'Chat history cleared'));
            } else {
                Notifications?.error(result.error || t('bossChat.failedClear', 'Failed to clear chat'));
            }
        } catch (error) {
            console.error('Failed to clear chat:', error);
            Notifications?.error(error.message || t('bossChat.failedClear', 'Failed to clear chat'));
        }
    }

    /**
     * Auto-resize textarea
     */
    autoResizeTextarea(textarea) {
        textarea.style.height = 'auto';
        textarea.style.height = Math.min(textarea.scrollHeight, 200) + 'px';
    }

    /**
     * Scroll messages to bottom
     */
    scrollToBottom() {
        if (this.messagesContainer) {
            this.messagesContainer.scrollTop = this.messagesContainer.scrollHeight;
        }
    }

    /**
     * Format timestamp
     */
    formatTime(timestamp) {
        if (!timestamp) return '';
        const date = new Date(timestamp * 1000);
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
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
     * Enable/disable async mode
     */
    setAsyncMode(enabled) {
        this.config.useAsyncMode = enabled;
        console.log(`Boss Chat async mode: ${enabled ? 'enabled' : 'disabled'}`);
    }

    /**
     * Cleanup resources
     */
    destroy() {
        this.closeSSE();
        this.stopJobPolling();
        this.stopStatusRefresh();
    }
}

// Initialize global instance
window.BossChatManager = new BossChatManager();
