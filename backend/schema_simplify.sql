USE hydrosave;

UPDATE IGNORE pumps SET pump_key = 'circulation' WHERE pump_key = 'water';
UPDATE IGNORE pump_log SET pump_key = 'circulation' WHERE pump_key = 'water';
INSERT IGNORE INTO pumps (device_id, pump_key) VALUES ('hydrosave-01', 'circulation');
UPDATE pumps SET mode = 'auto', is_on = 0
    WHERE device_id = 'hydrosave-01' AND pump_key = 'circulation';

UPDATE thresholds SET min_value = 20
    WHERE device_id = 'hydrosave-01' AND sensor_key = 'water_level_pct';$env:Path += ";C:\Program Files\MySQL\MySQL Server 8.0\bin"
