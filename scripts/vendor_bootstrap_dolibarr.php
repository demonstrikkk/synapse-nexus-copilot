<?php
/**
 * Bootstrap the local Dolibarr 24.x demo instance for Synapse Nexus.
 *
 * A headless Dolibarr auto-install can leave the API module disabled, the core
 * permission rows unregistered and the order numbering model unset. This script
 * makes the instance usable and idempotent:
 *
 *   - enables the API, third-party, product, stock, order and supplier modules;
 *   - registers the core module permissions the install did not load;
 *   - creates `nexus-reader` (read-only rights) and `nexus-writer` (admin);
 *   - stores the API keys supplied by the caller (Dolibarr encrypts them, so
 *     they cannot be set through the REST API);
 *   - sets the Saphir order numbering model and mask (SO{yy}{mm}-{0000});
 *   - normalises both users to entity 1.
 *
 * Run inside the Dolibarr container after install.lock exists:
 *
 *   docker cp scripts/vendor_bootstrap_dolibarr.php nexus-dolibarr:/tmp/bootstrap.php
 *   docker exec -e NEXUS_READ_KEY=... -e NEXUS_WRITE_KEY=... \
 *     nexus-dolibarr php /tmp/bootstrap.php
 *
 * The keys must match DOLIBARR_API_KEY and DOLIBARR_WRITE_API_KEY in .env.local.
 */
require '/var/www/html/master.inc.php';

$prefix = MAIN_DB_PREFIX;
$readKey = getenv('NEXUS_READ_KEY') ?: '';
$writeKey = getenv('NEXUS_WRITE_KEY') ?: '';
if ($readKey === '' || $writeKey === '') {
    fwrite(STDERR, "Set NEXUS_READ_KEY and NEXUS_WRITE_KEY.\n");
    exit(2);
}
if ($readKey === $writeKey) {
    fwrite(STDERR, "Read and write keys must differ.\n");
    exit(2);
}

function nexus_ensure_user($db, string $login, bool $admin, string $apiKey, string $email): int
{
    $user = new User($db);
    if ($user->fetch(0, $login) <= 0) {
        $user = new User($db);
        $user->login = $login;
        $user->lastname = 'Nexus';
        $user->firstname = ucfirst($login);
        $user->email = $email;
        $user->admin = $admin ? 1 : 0;
        $user->entity = 1;
        $user->statut = 1;
        $user->pass = bin2hex(random_bytes(16));
        $id = $user->create($user);
        if ($id <= 0) {
            fwrite(STDERR, "create failed for $login: " . $user->error . "\n");
            exit(1);
        }
        if ($user->fetch($id) <= 0) {
            fwrite(STDERR, "refetch failed for $login\n");
            exit(1);
        }
    }

    // The API key column is encrypted by Dolibarr; $user->update() is the only
    // supported way to write it.
    $user->api_key = $apiKey;
    $user->admin = $admin ? 1 : 0;
    $user->statut = 1;
    $user->entity = 1;
    if ($user->update($user) <= 0) {
        fwrite(STDERR, "update failed for $login: " . $user->error . "\n");
        exit(1);
    }
    return (int) $user->id;
}

// 1. Enable the modules the REST routes depend on.
foreach (array('API', 'SOCIETE', 'PRODUCT', 'STOCK', 'COMMANDE', 'FOURNISSEUR') as $module) {
    $name = 'MAIN_MODULE_' . $module;
    $db->query("INSERT INTO {$prefix}const (name, entity, value, type, visible, note)
        VALUES ('$name', 1, '1', 'chaine', 0, 'set by vendor bootstrap')
        ON DUPLICATE KEY UPDATE value = '1'");
}

// 2. Register permissions for modules whose rights_def rows were not inserted.
$modules = array('Societe', 'Product', 'Stock', 'Commande', 'Fournisseur');
foreach ($modules as $name) {
    $file = DOL_DOCUMENT_ROOT . '/core/modules/mod' . $name . '.class.php';
    if (!file_exists($file)) {
        fwrite(STDERR, "missing module file: $file\n");
        continue;
    }
    require_once $file;
    $class = 'mod' . $name;
    if (!class_exists($class)) {
        fwrite(STDERR, "missing class: $class\n");
        continue;
    }
    $module = new $class($db);
    if (empty($module->rights_class) || empty($module->rights)) {
        continue;
    }
    foreach ($module->rights as $right) {
        $id = (int) $right[0];
        $libelle = $db->escape($right[1]);
        $type = $db->escape($right[2] ?? 'r');
        $bydefault = (int) ($right[3] ?? 0);
        $perms = $db->escape($right[4]);
        $subperms = isset($right[5]) ? $db->escape($right[5]) : '';
        $sql = "INSERT IGNORE INTO {$prefix}rights_def
            (id, entity, libelle, module, module_origin, module_position, family, family_position, perms, subperms, type, bydefault, enabled)
            VALUES ($id, 1, '$libelle', '" . $db->escape($module->rights_class) . "', '', 0, '', 0, '$perms', '$subperms', '$type', $bydefault, 1)";
        $db->query($sql);
    }
}

// 3. Create the two users and store their keys.
$reader = nexus_ensure_user($db, 'nexus-reader', false, $readKey, 'reader@nexus.local');
$writer = nexus_ensure_user($db, 'nexus-writer', true, $writeKey, 'writer@nexus.local');

// 4. Reader: every read-style permission in the business modules, plus the
// self-service permission `/users/info` requires for a non-admin token.
$db->query("DELETE FROM {$prefix}user_rights WHERE fk_user = " . $reader);
$db->query("INSERT IGNORE INTO {$prefix}user_rights (fk_user, fk_id, entity)
    SELECT $reader, r.id, 1 FROM {$prefix}rights_def r
    WHERE r.module IN ('societe','produit','product','stock','commande','fournisseur')
      AND (r.subperms IN ('lire','voir','read') OR r.perms = 'lire'
           OR (r.perms = 'client' AND r.subperms = 'voir'))");
$db->query("INSERT IGNORE INTO {$prefix}user_rights (fk_user, fk_id, entity)
    SELECT $reader, r.id, 1 FROM {$prefix}rights_def r
    WHERE r.module = 'user' AND r.perms = 'self' AND r.subperms = 'creer'");

// 5. Writer: administrator, but hasRight() does not short-circuit on the admin
// flag, so it still needs explicit module rights for writes.
$db->query("DELETE FROM {$prefix}user_rights WHERE fk_user = " . $writer);
$db->query("INSERT IGNORE INTO {$prefix}user_rights (fk_user, fk_id, entity)
    SELECT $writer, r.id, 1 FROM {$prefix}rights_def r
    WHERE r.module IN ('societe','produit','product','stock','commande','fournisseur')");

// 6. Order numbering: without a model, validation leaves `ref` empty.
$db->query("DELETE FROM {$prefix}const WHERE name IN ('COMMANDE_ADDON','COMMANDE_SAPHIR_MASK') AND entity = 1");
$db->query("INSERT INTO {$prefix}const (name, entity, value, type, visible, note)
    VALUES ('COMMANDE_ADDON', 1, 'mod_commande_saphir', 'chaine', 0, 'set by vendor bootstrap'),
           ('COMMANDE_SAPHIR_MASK', 1, 'SO{yy}{mm}-{0000}', 'chaine', 0, 'set by vendor bootstrap')");

$out = array('users' => array('reader' => $reader, 'writer' => $writer));
foreach (array('reader' => $reader, 'writer' => $writer) as $label => $id) {
    $res = $db->query("SELECT COUNT(*) AS nb FROM {$prefix}user_rights WHERE fk_user = " . $id);
    $row = $res ? $db->fetch_object($res) : null;
    $out['rights'][$label] = $row ? (int) $row->nb : null;
}
$res = $db->query("SELECT name, value FROM {$prefix}const WHERE name IN ('COMMANDE_ADDON','COMMANDE_SAPHIR_MASK') ORDER BY name");
$out['numbering'] = array();
while ($res && ($row = $db->fetch_object($res))) {
    $out['numbering'][$row->name] = $row->value;
}
echo json_encode($out, JSON_PRETTY_PRINT) . "\n";
