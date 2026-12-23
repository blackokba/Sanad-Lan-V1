-- SQLite schema exported from server/models.py. Python-side defaults are applied by SQLAlchemy.

PRAGMA foreign_keys=ON;

CREATE TABLE login_windows (
	bucket VARCHAR(64) NOT NULL, 
	attempts INTEGER NOT NULL, 
	started_at DATETIME NOT NULL, 
	PRIMARY KEY (bucket)
);

CREATE INDEX ix_login_windows_started_at ON login_windows (started_at);

CREATE TABLE stock_items (
	id INTEGER NOT NULL, 
	sku VARCHAR(48) NOT NULL, 
	name VARCHAR(90) NOT NULL, 
	category VARCHAR(16) NOT NULL, 
	quantity INTEGER NOT NULL, 
	minimum INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (quantity >= 0 AND minimum >= 0), 
	UNIQUE (sku)
);

CREATE TABLE users (
	id INTEGER NOT NULL, 
	username VARCHAR(48) NOT NULL, 
	display_name VARCHAR(90) NOT NULL, 
	password_hash VARCHAR(256) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	active BOOLEAN NOT NULL, 
	can_remote BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (role in ('admin','technician','employee')), 
	UNIQUE (username)
);

CREATE TABLE announcements (
	id INTEGER NOT NULL, 
	title VARCHAR(120) NOT NULL, 
	message TEXT NOT NULL, 
	author_id INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	through DATE NOT NULL, 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(author_id) REFERENCES users (id)
);

CREATE TABLE assets (
	id INTEGER NOT NULL, 
	code VARCHAR(48) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	kind VARCHAR(24) NOT NULL, 
	serial VARCHAR(100) NOT NULL, 
	location VARCHAR(120) NOT NULL, 
	assignee_id INTEGER, 
	purchased_on DATE NOT NULL, 
	warranty_end DATE NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	remote_id VARCHAR(16), 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (warranty_end >= purchased_on), 
	UNIQUE (code), 
	UNIQUE (serial), 
	FOREIGN KEY(assignee_id) REFERENCES users (id), 
	UNIQUE (remote_id)
);

CREATE INDEX ix_assets_assignee_id ON assets (assignee_id);

CREATE INDEX ix_assets_kind ON assets (kind);

CREATE INDEX ix_assets_status ON assets (status);

CREATE TABLE audit_log (
	id INTEGER NOT NULL, 
	at DATETIME NOT NULL, 
	actor_id INTEGER, 
	source VARCHAR(96) NOT NULL, 
	action VARCHAR(64) NOT NULL, 
	target VARCHAR(190) NOT NULL, 
	detail TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_audit_log_action ON audit_log (action);

CREATE INDEX ix_audit_log_at ON audit_log (at);

CREATE TABLE web_sessions (
	digest VARCHAR(64) NOT NULL, 
	csrf VARCHAR(64) NOT NULL, 
	user_id INTEGER, 
	created_at DATETIME NOT NULL, 
	last_seen DATETIME NOT NULL, 
	expires_at DATETIME NOT NULL, 
	PRIMARY KEY (digest), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_web_sessions_expires_at ON web_sessions (expires_at);

CREATE INDEX ix_web_sessions_user_id ON web_sessions (user_id);

CREATE TABLE asset_events (
	id INTEGER NOT NULL, 
	at DATETIME NOT NULL, 
	asset_id INTEGER NOT NULL, 
	actor_id INTEGER, 
	note TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_asset_events_asset_id ON asset_events (asset_id);

CREATE TABLE client_pairings (
	asset_id INTEGER NOT NULL, 
	employee_id INTEGER NOT NULL, 
	token_hash VARCHAR(64), 
	created_at DATETIME NOT NULL, 
	last_seen DATETIME, 
	hostname VARCHAR(100), 
	cpu_percent FLOAT, 
	memory_percent FLOAT, 
	memory_gib FLOAT, 
	disk_free_gib FLOAT, 
	disk_total_gib FLOAT, 
	sent_mib FLOAT, 
	received_mib FLOAT, 
	PRIMARY KEY (asset_id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(employee_id) REFERENCES users (id), 
	UNIQUE (token_hash)
);

CREATE TABLE maintenance (
	id INTEGER NOT NULL, 
	asset_id INTEGER NOT NULL, 
	description VARCHAR(240) NOT NULL, 
	scheduled_on DATE NOT NULL, 
	remind_days INTEGER NOT NULL, 
	technician_id INTEGER NOT NULL, 
	finished_at DATETIME, 
	result TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(technician_id) REFERENCES users (id)
);

CREATE INDEX ix_maintenance_asset_id ON maintenance (asset_id);

CREATE INDEX ix_maintenance_scheduled_on ON maintenance (scheduled_on);

CREATE TABLE printers (
	asset_id INTEGER NOT NULL, 
	address VARCHAR(15) NOT NULL, 
	device_index INTEGER NOT NULL, 
	tray_index INTEGER NOT NULL, 
	supply_index INTEGER NOT NULL, 
	checked_at DATETIME, 
	state VARCHAR(24) NOT NULL, 
	toner INTEGER, 
	paper INTEGER, 
	PRIMARY KEY (asset_id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	UNIQUE (address)
);

CREATE TABLE stock_movements (
	id INTEGER NOT NULL, 
	item_id INTEGER NOT NULL, 
	asset_id INTEGER, 
	actor_id INTEGER NOT NULL, 
	delta INTEGER NOT NULL, 
	note VARCHAR(240) NOT NULL, 
	at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (delta <> 0), 
	FOREIGN KEY(item_id) REFERENCES stock_items (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_stock_movements_item_id ON stock_movements (item_id);

CREATE TABLE tickets (
	id INTEGER NOT NULL, 
	subject VARCHAR(140) NOT NULL, 
	description TEXT NOT NULL, 
	priority VARCHAR(16) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	asset_id INTEGER, 
	owner_id INTEGER NOT NULL, 
	technician_id INTEGER, 
	created_at DATETIME NOT NULL, 
	resolved_at DATETIME, 
	PRIMARY KEY (id), 
	CHECK (status in ('new','in_progress','resolved')), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(owner_id) REFERENCES users (id), 
	FOREIGN KEY(technician_id) REFERENCES users (id)
);

CREATE INDEX ix_tickets_asset_id ON tickets (asset_id);

CREATE INDEX ix_tickets_created_at ON tickets (created_at);

CREATE INDEX ix_tickets_owner_id ON tickets (owner_id);

CREATE INDEX ix_tickets_status ON tickets (status);

CREATE INDEX ix_tickets_technician_id ON tickets (technician_id);

CREATE TABLE remote_consents (
	id INTEGER NOT NULL, 
	ticket_id INTEGER NOT NULL, 
	asset_id INTEGER NOT NULL, 
	employee_id INTEGER NOT NULL, 
	technician_id INTEGER NOT NULL, 
	state VARCHAR(20) NOT NULL, 
	open_ticket INTEGER, 
	requested_at DATETIME NOT NULL, 
	valid_until DATETIME NOT NULL, 
	decision_at DATETIME, 
	launched_at DATETIME, 
	closed_at DATETIME, 
	outcome VARCHAR(400), 
	PRIMARY KEY (id), 
	CHECK (state in ('pending','approved','denied','cancelled','expired','launched','closed')), 
	FOREIGN KEY(ticket_id) REFERENCES tickets (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(employee_id) REFERENCES users (id), 
	FOREIGN KEY(technician_id) REFERENCES users (id), 
	UNIQUE (open_ticket)
);

CREATE INDEX ix_remote_consents_state ON remote_consents (state);

CREATE INDEX ix_remote_consents_ticket_id ON remote_consents (ticket_id);

CREATE TABLE ticket_events (
	id INTEGER NOT NULL, 
	ticket_id INTEGER NOT NULL, 
	actor_id INTEGER, 
	kind VARCHAR(32) NOT NULL, 
	message TEXT NOT NULL, 
	at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(ticket_id) REFERENCES tickets (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_ticket_events_ticket_id ON ticket_events (ticket_id);

CREATE TABLE ticket_images (
	ticket_id INTEGER NOT NULL, 
	image BLOB NOT NULL, 
	PRIMARY KEY (ticket_id), 
	FOREIGN KEY(ticket_id) REFERENCES tickets (id)
);
