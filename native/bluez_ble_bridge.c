/*
 * Self-contained Linux BlueZ GATT BLE bridge for JChess Desktop <-> Android offline play.
 * Uses libsystemd sd-bus (<systemd/sd-bus.h>) directly — zero Python D-Bus dependencies.
 *
 * Wire protocol (newline-delimited UTF-8 on stdin/stdout):
 *   stdin commands:
 *     CHECK_PREFLIGHT
 *     HOST|<handle|tc|variant|side>
 *     SCAN
 *     CONNECT|<index>
 *     SEND|<payload>
 *     STOP
 *     DISCONNECT
 *   stdout events:
 *     BLE_PREFLIGHT|OK | BLE_PREFLIGHT|<reason>
 *     BLE_STATUS|<text>
 *     BLE_PEER|<name (suffix)>
 *     BLE_CHALLENGE|<handle|tc|variant|side>
 *     BLE_LINK_RECONNECTED
 *     BLE_LINK_LOST|<reason>
 *     <incoming move / protocol frame>
 */

#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <systemd/sd-bus.h>
#include <time.h>
#include <unistd.h>

#define BLUEZ_SERVICE "org.bluez"
#define SERVICE_UUID "9b2d0001-6a63-6865-7373-626c65676174"
#define MOVE_CHAR_UUID "9b2d0002-6a63-6865-7373-626c65676174"
#define CHALLENGE_CHAR_UUID "9b2d0003-6a63-6865-7373-626c65676174"

#define APP_ROOT_PATH "/io/github/jingyonglee/jchess/gatt"
#define SVC_PATH "/io/github/jingyonglee/jchess/gatt/service0"
#define MOVE_CHAR_PATH "/io/github/jingyonglee/jchess/gatt/service0/char0"
#define CHAL_CHAR_PATH "/io/github/jingyonglee/jchess/gatt/service0/char1"
#define ADV_PATH "/io/github/jingyonglee/jchess/adv0"

#define MAX_PEERS 32

typedef struct {
    char path[256];
    char name[128];
    char addr[32];
} PeerEntry;

typedef struct {
    sd_bus *bus;
    char adapter_path[128];
    bool hosting;
    bool scanning;
    bool peer_notifying;
    bool app_registered;
    bool adv_registered;
    char host_challenge[256];
    char last_notify_val[512];
    size_t last_notify_len;
    uint64_t host_gen;
    sd_bus_slot *slot_om;
    sd_bus_slot *slot_svc;
    sd_bus_slot *slot_move;
    sd_bus_slot *slot_chal;
    sd_bus_slot *slot_adv;
    sd_bus_slot *slot_reg_app;
    sd_bus_slot *slot_reg_adv;
    sd_bus_slot *slot_sig_ifaces;
    sd_bus_slot *slot_sig_props;
    PeerEntry peers[MAX_PEERS];
    size_t peer_count;
    char connected_dev_path[256];
    char remote_move_char_path[256];
    char remote_chal_char_path[256];
} BridgeState;

static void emit_line(const char *line) {
    fputs(line, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

static bool find_adapter(BridgeState *st) {
    st->adapter_path[0] = '\0';
    sd_bus_error err = SD_BUS_ERROR_NULL;
    sd_bus_message *reply = NULL;
    int r = sd_bus_call_method(
        st->bus,
        BLUEZ_SERVICE,
        "/",
        "org.freedesktop.DBus.ObjectManager",
        "GetManagedObjects",
        &err,
        &reply,
        ""
    );
    if (r < 0) {
        sd_bus_error_free(&err);
        return false;
    }

    r = sd_bus_message_enter_container(reply, 'a', "{oa{sa{sv}}}");
    while (r > 0 && sd_bus_message_enter_container(reply, 'e', "oa{sa{sv}}") > 0) {
        const char *obj_path = NULL;
        if (sd_bus_message_read(reply, "o", &obj_path) < 0) break;
        if (sd_bus_message_enter_container(reply, 'a', "{sa{sv}}") > 0) {
            while (sd_bus_message_enter_container(reply, 'e', "sa{sv}") > 0) {
                const char *iface = NULL;
                if (sd_bus_message_read(reply, "s", &iface) < 0) break;
                if (strcmp(iface, "org.bluez.Adapter1") == 0 && st->adapter_path[0] == '\0') {
                    snprintf(st->adapter_path, sizeof(st->adapter_path), "%s", obj_path);
                }
                sd_bus_message_skip(reply, "a{sv}");
                sd_bus_message_exit_container(reply);
            }
            sd_bus_message_exit_container(reply);
        }
        sd_bus_message_exit_container(reply);
    }
    sd_bus_message_unref(reply);
    sd_bus_error_free(&err);
    return st->adapter_path[0] != '\0';
}

static bool adapter_is_powered(BridgeState *st) {
    if (st->adapter_path[0] == '\0') return false;
    int powered = 0;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_get_property_trivial(
        st->bus,
        BLUEZ_SERVICE,
        st->adapter_path,
        "org.bluez.Adapter1",
        "Powered",
        &err,
        'b',
        &powered
    );
    sd_bus_error_free(&err);
    return r >= 0 && powered != 0;
}

static void emit_preflight(BridgeState *st) {
    if (!find_adapter(st)) {
        emit_line("BLE_PREFLIGHT|No Bluetooth adapter found");
    } else if (!adapter_is_powered(st)) {
        emit_line("BLE_PREFLIGHT|BT_OFF");
    } else {
        emit_line("BLE_PREFLIGHT|READY");
    }
}

static void enable_bluetooth(BridgeState *st) {
    if (!find_adapter(st)) {
        emit_line("BLE_PREFLIGHT|No Bluetooth adapter found");
        emit_line("BLE_STATUS|No Bluetooth adapter found");
        return;
    }
    if (adapter_is_powered(st)) {
        emit_line("BLE_PREFLIGHT|READY");
        return;
    }
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_set_property(
        st->bus,
        BLUEZ_SERVICE,
        st->adapter_path,
        "org.bluez.Adapter1",
        "Powered",
        &err,
        "b",
        1
    );
    if (r < 0) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|Turn on Bluetooth failed: %s",
                 err.message ? err.message : strerror(-r));
        emit_line("BLE_PREFLIGHT|BT_OFF");
        emit_line(msg);
        sd_bus_error_free(&err);
        return;
    }
    sd_bus_error_free(&err);
    emit_preflight(st);
}

static int prop_svc_uuid(sd_bus *b, const char *p, const char *i, const char *prop,
                         sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "s", SERVICE_UUID);
}

static int prop_svc_primary(sd_bus *b, const char *p, const char *i, const char *prop,
                            sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "b", 1);
}

static int prop_move_uuid(sd_bus *b, const char *p, const char *i, const char *prop,
                          sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "s", MOVE_CHAR_UUID);
}

static int prop_chal_uuid(sd_bus *b, const char *p, const char *i, const char *prop,
                          sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "s", CHALLENGE_CHAR_UUID);
}

static int prop_char_service(sd_bus *b, const char *p, const char *i, const char *prop,
                             sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "o", SVC_PATH);
}

static int prop_move_flags(sd_bus *b, const char *p, const char *i, const char *prop,
                           sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "as", 3, "read", "write", "notify");
}

static int prop_chal_flags(sd_bus *b, const char *p, const char *i, const char *prop,
                           sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "as", 1, "read");
}

static int prop_move_value(sd_bus *b, const char *p, const char *i, const char *prop,
                           sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)err;
    BridgeState *st = (BridgeState *)ud;
    return sd_bus_message_append_array(reply, 'y', st->last_notify_val, st->last_notify_len);
}

static int method_move_read(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)err;
    BridgeState *st = (BridgeState *)ud;
    sd_bus_message *reply = NULL;
    int r = sd_bus_message_new_method_return(m, &reply);
    if (r < 0) return r;
    r = sd_bus_message_append_array(reply, 'y', st->last_notify_val, st->last_notify_len);
    if (r >= 0) r = sd_bus_send(sd_bus_message_get_bus(m), reply, NULL);
    sd_bus_message_unref(reply);
    return r;
}

static int method_move_write(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)ud; (void)err;
    const void *data = NULL;
    size_t len = 0;
    int r = sd_bus_message_read_array(m, 'y', &data, &len);
    if (r < 0) return r;
    if (len > 0 && len < 512) {
        char buf[512];
        memcpy(buf, data, len);
        buf[len] = '\0';
        while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) {
            buf[--len] = '\0';
        }
        if (len > 0) emit_line(buf);
    }
    return sd_bus_reply_method_return(m, "");
}

static int method_move_start_notify(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)err;
    BridgeState *st = (BridgeState *)ud;
    st->peer_notifying = true;
    emit_line("BLE_LINK_RECONNECTED");
    emit_line("BLE_STATUS|Challenger connected · Waiting for accept");
    return sd_bus_reply_method_return(m, "");
}

static int method_move_stop_notify(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)err;
    BridgeState *st = (BridgeState *)ud;
    if (st->peer_notifying) {
        st->peer_notifying = false;
        emit_line("BLE_LINK_LOST|gatt_disc");
    }
    return sd_bus_reply_method_return(m, "");
}

static int method_chal_read(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)err;
    BridgeState *st = (BridgeState *)ud;
    sd_bus_message *reply = NULL;
    int r = sd_bus_message_new_method_return(m, &reply);
    if (r < 0) return r;
    r = sd_bus_message_append_array(reply, 'y', st->host_challenge, strlen(st->host_challenge));
    if (r >= 0) r = sd_bus_send(sd_bus_message_get_bus(m), reply, NULL);
    sd_bus_message_unref(reply);
    return r;
}

static int prop_adv_type(sd_bus *b, const char *p, const char *i, const char *prop,
                         sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "s", "peripheral");
}

static int prop_adv_uuids(sd_bus *b, const char *p, const char *i, const char *prop,
                          sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "as", 1, SERVICE_UUID);
}

static int prop_adv_name(sd_bus *b, const char *p, const char *i, const char *prop,
                         sd_bus_message *reply, void *ud, sd_bus_error *err) {
    (void)b; (void)p; (void)i; (void)prop; (void)ud; (void)err;
    return sd_bus_message_append(reply, "s", "JChess Desktop");
}

static int method_adv_release(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)err;
    BridgeState *st = (BridgeState *)ud;
    st->adv_registered = false;
    return sd_bus_reply_method_return(m, "");
}

static const sd_bus_vtable gatt_svc_vtable[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_PROPERTY("UUID", "s", prop_svc_uuid, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Primary", "b", prop_svc_primary, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_VTABLE_END
};

static const sd_bus_vtable gatt_move_vtable[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_PROPERTY("UUID", "s", prop_move_uuid, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Service", "o", prop_char_service, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Flags", "as", prop_move_flags, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Value", "ay", prop_move_value, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
    SD_BUS_METHOD("ReadValue", "a{sv}", "ay", method_move_read, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("WriteValue", "aya{sv}", "", method_move_write, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("StartNotify", "", "", method_move_start_notify, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("StopNotify", "", "", method_move_stop_notify, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_VTABLE_END
};

static const sd_bus_vtable gatt_chal_vtable[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_PROPERTY("UUID", "s", prop_chal_uuid, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Service", "o", prop_char_service, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Flags", "as", prop_chal_flags, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_METHOD("ReadValue", "a{sv}", "ay", method_chal_read, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_VTABLE_END
};

static const sd_bus_vtable adv_vtable[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_PROPERTY("Type", "s", prop_adv_type, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("ServiceUUIDs", "as", prop_adv_uuids, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("LocalName", "s", prop_adv_name, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_METHOD("Release", "", "", method_adv_release, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_VTABLE_END
};

static void stop_all(BridgeState *st) {
    st->host_gen++;
    st->slot_reg_app = sd_bus_slot_unref(st->slot_reg_app);
    st->slot_reg_adv = sd_bus_slot_unref(st->slot_reg_adv);
    if (st->scanning && st->adapter_path[0] != '\0') {
        sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->adapter_path,
                           "org.bluez.Adapter1", "StopDiscovery", NULL, NULL, "");
        st->scanning = false;
    }
    if (st->adv_registered && st->adapter_path[0] != '\0') {
        sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->adapter_path,
                           "org.bluez.LEAdvertisingManager1", "UnregisterAdvertisement",
                           NULL, NULL, "o", ADV_PATH);
        st->adv_registered = false;
    }
    if (st->app_registered && st->adapter_path[0] != '\0') {
        sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->adapter_path,
                           "org.bluez.GattManager1", "UnregisterApplication",
                           NULL, NULL, "o", APP_ROOT_PATH);
        st->app_registered = false;
    }
    if (st->connected_dev_path[0] != '\0') {
        sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->connected_dev_path,
                           "org.bluez.Device1", "Disconnect", NULL, NULL, "");
        st->connected_dev_path[0] = '\0';
    }
    st->remote_move_char_path[0] = '\0';
    st->remote_chal_char_path[0] = '\0';
    st->hosting = false;
    st->peer_notifying = false;
    st->slot_om = sd_bus_slot_unref(st->slot_om);
    st->slot_svc = sd_bus_slot_unref(st->slot_svc);
    st->slot_move = sd_bus_slot_unref(st->slot_move);
    st->slot_chal = sd_bus_slot_unref(st->slot_chal);
    st->slot_adv = sd_bus_slot_unref(st->slot_adv);
}

static int on_register_adv_reply(sd_bus_message *m, void *ud, sd_bus_error *ret_err) {
    (void)ret_err;
    BridgeState *st = (BridgeState *)ud;
    st->slot_reg_adv = sd_bus_slot_unref(st->slot_reg_adv);
    if (!st->app_registered) return 0;
    const sd_bus_error *err = sd_bus_message_get_error(m);
    if (err) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|BLE advertise failed: %s",
                 err->message ? err->message : (err->name ? err->name : "unknown"));
        emit_line(msg);
        stop_all(st);
        return 0;
    }
    st->adv_registered = true;
    st->hosting = true;
    emit_line("BLE_STATUS|Hosting · Waiting for challenger");
    return 0;
}

static int on_register_app_reply(sd_bus_message *m, void *ud, sd_bus_error *ret_err) {
    (void)ret_err;
    BridgeState *st = (BridgeState *)ud;
    st->slot_reg_app = sd_bus_slot_unref(st->slot_reg_app);
    if (!st->slot_om) return 0;
    const sd_bus_error *err = sd_bus_message_get_error(m);
    if (err) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|GATT register failed: %s",
                 err->message ? err->message : (err->name ? err->name : "unknown"));
        emit_line(msg);
        stop_all(st);
        return 0;
    }
    st->app_registered = true;

    /* Async RegisterAdvertisement so our event loop can answer BlueZ's Properties.GetAll callback. */
    int r = sd_bus_call_method_async(
        st->bus, &st->slot_reg_adv,
        BLUEZ_SERVICE, st->adapter_path,
        "org.bluez.LEAdvertisingManager1", "RegisterAdvertisement",
        on_register_adv_reply, st,
        "oa{sv}", ADV_PATH, 0
    );
    if (r < 0) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|BLE advertise failed: %s", strerror(-r));
        emit_line(msg);
        stop_all(st);
    }
    return 0;
}

static void start_host(BridgeState *st, const char *challenge_info) {
    stop_all(st);
    if (!find_adapter(st)) {
        emit_line("BLE_PREFLIGHT|No Bluetooth adapter found");
        emit_line("BLE_STATUS|No Bluetooth adapter found");
        return;
    }
    if (!adapter_is_powered(st)) {
        emit_line("BLE_PREFLIGHT|BT_OFF");
        emit_line("BLE_STATUS|Turn on Bluetooth first");
        return;
    }
    snprintf(st->host_challenge, sizeof(st->host_challenge), "%s",
             (challenge_info && challenge_info[0]) ? challenge_info : "Player|5+0|std|white");

    if (sd_bus_add_object_manager(st->bus, &st->slot_om, APP_ROOT_PATH) < 0 ||
        sd_bus_add_object_vtable(st->bus, &st->slot_svc, SVC_PATH, "org.bluez.GattService1", gatt_svc_vtable, st) < 0 ||
        sd_bus_add_object_vtable(st->bus, &st->slot_move, MOVE_CHAR_PATH, "org.bluez.GattCharacteristic1", gatt_move_vtable, st) < 0 ||
        sd_bus_add_object_vtable(st->bus, &st->slot_chal, CHAL_CHAR_PATH, "org.bluez.GattCharacteristic1", gatt_chal_vtable, st) < 0 ||
        sd_bus_add_object_vtable(st->bus, &st->slot_adv, ADV_PATH, "org.bluez.LEAdvertisement1", adv_vtable, st) < 0) {
        emit_line("BLE_STATUS|Failed to export BlueZ GATT objects");
        stop_all(st);
        return;
    }

    /* Async RegisterApplication so our event loop can answer BlueZ's ObjectManager.GetManagedObjects callback. */
    int r = sd_bus_call_method_async(
        st->bus, &st->slot_reg_app,
        BLUEZ_SERVICE, st->adapter_path,
        "org.bluez.GattManager1", "RegisterApplication",
        on_register_app_reply, st,
        "oa{sv}", APP_ROOT_PATH, 0
    );
    if (r < 0) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|GATT register failed: %s", strerror(-r));
        emit_line(msg);
        stop_all(st);
        return;
    }
}

static void record_discovered_peer(BridgeState *st, const char *path, const char *name, const char *addr) {
    for (size_t i = 0; i < st->peer_count; i++) {
        if (strcmp(st->peers[i].path, path) == 0) return;
    }
    if (st->peer_count >= MAX_PEERS) return;
    PeerEntry *pe = &st->peers[st->peer_count++];
    snprintf(pe->path, sizeof(pe->path), "%s", path);
    snprintf(pe->name, sizeof(pe->name), "%s", (name && name[0]) ? name : "Nearby Table");
    snprintf(pe->addr, sizeof(pe->addr), "%s", (addr && addr[0]) ? addr : "00:00");
    const char *suf = strlen(pe->addr) >= 5 ? pe->addr + strlen(pe->addr) - 5 : pe->addr;
    char out[256];
    snprintf(out, sizeof(out), "BLE_PEER|%s (%s)", pe->name, suf);
    emit_line(out);
}

static void scan_existing_peers(BridgeState *st) {
    sd_bus_message *reply = NULL;
    if (sd_bus_call_method(st->bus, BLUEZ_SERVICE, "/", "org.freedesktop.DBus.ObjectManager",
                           "GetManagedObjects", NULL, &reply, "") < 0) {
        return;
    }
    if (sd_bus_message_enter_container(reply, 'a', "{oa{sa{sv}}}") > 0) {
        while (sd_bus_message_enter_container(reply, 'e', "oa{sa{sv}}") > 0) {
            const char *obj_path = NULL;
            if (sd_bus_message_read(reply, "o", &obj_path) < 0) break;
            bool has_svc = false;
            char name[128] = {0};
            char addr[32] = {0};
            if (sd_bus_message_enter_container(reply, 'a', "{sa{sv}}") > 0) {
                while (sd_bus_message_enter_container(reply, 'e', "sa{sv}") > 0) {
                    const char *iface = NULL;
                    if (sd_bus_message_read(reply, "s", &iface) < 0) break;
                    if (strcmp(iface, "org.bluez.Device1") == 0) {
                        if (sd_bus_message_enter_container(reply, 'a', "{sv}") > 0) {
                            while (sd_bus_message_enter_container(reply, 'e', "sv") > 0) {
                                const char *k = NULL;
                                if (sd_bus_message_read(reply, "s", &k) < 0) break;
                                if (strcmp(k, "UUIDs") == 0) {
                                    if (sd_bus_message_enter_container(reply, 'v', "as") > 0) {
                                        if (sd_bus_message_enter_container(reply, 'a', "s") > 0) {
                                            const char *u = NULL;
                                            while (sd_bus_message_read(reply, "s", &u) > 0) {
                                                if (strcasecmp(u, SERVICE_UUID) == 0) has_svc = true;
                                            }
                                            sd_bus_message_exit_container(reply);
                                        }
                                        sd_bus_message_exit_container(reply);
                                    }
                                } else if (strcmp(k, "Alias") == 0 || strcmp(k, "Name") == 0) {
                                    const char *v = NULL;
                                    if (sd_bus_message_read(reply, "v", "s", &v) >= 0 && v && name[0] == '\0') {
                                        snprintf(name, sizeof(name), "%s", v);
                                    }
                                } else if (strcmp(k, "Address") == 0) {
                                    const char *v = NULL;
                                    if (sd_bus_message_read(reply, "v", "s", &v) >= 0 && v) {
                                        snprintf(addr, sizeof(addr), "%s", v);
                                    }
                                } else {
                                    sd_bus_message_skip(reply, "v");
                                }
                                sd_bus_message_exit_container(reply);
                            }
                            sd_bus_message_exit_container(reply);
                        }
                    } else {
                        sd_bus_message_skip(reply, "a{sv}");
                    }
                    sd_bus_message_exit_container(reply);
                }
                sd_bus_message_exit_container(reply);
            }
            if (has_svc) record_discovered_peer(st, obj_path, name, addr);
            sd_bus_message_exit_container(reply);
        }
    }
    sd_bus_message_unref(reply);
}

static void start_scan(BridgeState *st) {
    stop_all(st);
    if (!find_adapter(st)) {
        emit_line("BLE_PREFLIGHT|No Bluetooth adapter found");
        emit_line("BLE_STATUS|No Bluetooth adapter found");
        return;
    }
    if (!adapter_is_powered(st)) {
        emit_line("BLE_PREFLIGHT|BT_OFF");
        emit_line("BLE_STATUS|Turn on Bluetooth first");
        return;
    }
    st->peer_count = 0;
    /* Best-effort LE transport filter so BlueZ actively scans BLE advertisements. */
    sd_bus_message *filt = NULL;
    if (sd_bus_message_new_method_call(st->bus, &filt, BLUEZ_SERVICE, st->adapter_path,
                                       "org.bluez.Adapter1", "SetDiscoveryFilter") >= 0) {
        if (sd_bus_message_open_container(filt, 'a', "{sv}") >= 0) {
            if (sd_bus_message_open_container(filt, 'e', "sv") >= 0) {
                sd_bus_message_append(filt, "s", "Transport");
                sd_bus_message_open_container(filt, 'v', "s");
                sd_bus_message_append(filt, "s", "le");
                sd_bus_message_close_container(filt);
                sd_bus_message_close_container(filt);
            }
            sd_bus_message_close_container(filt);
        }
        sd_bus_call(st->bus, filt, 0, NULL, NULL);
        sd_bus_message_unref(filt);
    }
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->adapter_path,
                               "org.bluez.Adapter1", "StartDiscovery", &err, NULL, "");
    if (r < 0 && (!err.name || strcmp(err.name, "org.bluez.Error.InProgress") != 0)) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|Scan failed: %s", err.message ? err.message : strerror(-r));
        emit_line(msg);
        sd_bus_error_free(&err);
        return;
    }
    sd_bus_error_free(&err);
    st->scanning = true;
    emit_line("BLE_STATUS|Scanning nearby...");
    scan_existing_peers(st);
}

static bool resolve_remote_chars(BridgeState *st) {
    st->remote_move_char_path[0] = '\0';
    st->remote_chal_char_path[0] = '\0';
    sd_bus_message *reply = NULL;
    if (sd_bus_call_method(st->bus, BLUEZ_SERVICE, "/", "org.freedesktop.DBus.ObjectManager",
                           "GetManagedObjects", NULL, &reply, "") < 0) {
        return false;
    }
    size_t dev_len = strlen(st->connected_dev_path);
    if (sd_bus_message_enter_container(reply, 'a', "{oa{sa{sv}}}") > 0) {
        while (sd_bus_message_enter_container(reply, 'e', "oa{sa{sv}}") > 0) {
            const char *obj_path = NULL;
            if (sd_bus_message_read(reply, "o", &obj_path) < 0) break;
            bool under_dev = strncmp(obj_path, st->connected_dev_path, dev_len) == 0;
            if (sd_bus_message_enter_container(reply, 'a', "{sa{sv}}") > 0) {
                while (sd_bus_message_enter_container(reply, 'e', "sa{sv}") > 0) {
                    const char *iface = NULL;
                    if (sd_bus_message_read(reply, "s", &iface) < 0) break;
                    if (under_dev && strcmp(iface, "org.bluez.GattCharacteristic1") == 0) {
                        if (sd_bus_message_enter_container(reply, 'a', "{sv}") > 0) {
                            while (sd_bus_message_enter_container(reply, 'e', "sv") > 0) {
                                const char *k = NULL;
                                if (sd_bus_message_read(reply, "s", &k) < 0) break;
                                if (strcmp(k, "UUID") == 0) {
                                    const char *u = NULL;
                                    if (sd_bus_message_read(reply, "v", "s", &u) >= 0 && u) {
                                        if (strcasecmp(u, MOVE_CHAR_UUID) == 0) {
                                            snprintf(st->remote_move_char_path, sizeof(st->remote_move_char_path), "%s", obj_path);
                                        } else if (strcasecmp(u, CHALLENGE_CHAR_UUID) == 0) {
                                            snprintf(st->remote_chal_char_path, sizeof(st->remote_chal_char_path), "%s", obj_path);
                                        }
                                    }
                                } else {
                                    sd_bus_message_skip(reply, "v");
                                }
                                sd_bus_message_exit_container(reply);
                            }
                            sd_bus_message_exit_container(reply);
                        }
                    } else {
                        sd_bus_message_skip(reply, "a{sv}");
                    }
                    sd_bus_message_exit_container(reply);
                }
                sd_bus_message_exit_container(reply);
            }
            sd_bus_message_exit_container(reply);
        }
    }
    sd_bus_message_unref(reply);
    return st->remote_move_char_path[0] != '\0';
}

static void connect_peer(BridgeState *st, size_t idx) {
    if (idx >= st->peer_count) return;
    if (st->scanning && st->adapter_path[0] != '\0') {
        sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->adapter_path,
                           "org.bluez.Adapter1", "StopDiscovery", NULL, NULL, "");
        st->scanning = false;
    }
    emit_line("BLE_STATUS|Connecting...");
    snprintf(st->connected_dev_path, sizeof(st->connected_dev_path), "%s", st->peers[idx].path);
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->connected_dev_path,
                               "org.bluez.Device1", "Connect", &err, NULL, "");
    if (r < 0) {
        char msg[256];
        snprintf(msg, sizeof(msg), "BLE_STATUS|Connect failed: %s", err.message ? err.message : strerror(-r));
        emit_line(msg);
        sd_bus_error_free(&err);
        st->connected_dev_path[0] = '\0';
        return;
    }
    sd_bus_error_free(&err);

    for (int attempt = 0; attempt < 50; attempt++) {
        while (sd_bus_process(st->bus, NULL) > 0) {}
        if (resolve_remote_chars(st)) break;
        struct timespec ts = { 0, 100000000L };
        nanosleep(&ts, NULL);
    }
    if (st->remote_move_char_path[0] == '\0') {
        emit_line("BLE_STATUS|Chess service not found");
        return;
    }
    sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->remote_move_char_path,
                       "org.bluez.GattCharacteristic1", "StartNotify", NULL, NULL, "");

    if (st->remote_chal_char_path[0] != '\0') {
        sd_bus_message *reply = NULL;
        if (sd_bus_call_method(st->bus, BLUEZ_SERVICE, st->remote_chal_char_path,
                               "org.bluez.GattCharacteristic1", "ReadValue",
                               NULL, &reply, "a{sv}", 0) >= 0) {
            const void *data = NULL;
            size_t len = 0;
            if (sd_bus_message_read_array(reply, 'y', &data, &len) >= 0 && len > 0 && len < 240) {
                char info[256];
                memcpy(info, data, len);
                info[len] = '\0';
                char out[300];
                snprintf(out, sizeof(out), "BLE_CHALLENGE|%s", info);
                emit_line(out);
            } else {
                emit_line("BLE_CHALLENGE|Nearby Host|5+0|std|white");
            }
            sd_bus_message_unref(reply);
        } else {
            emit_line("BLE_CHALLENGE|Nearby Host|5+0|std|white");
        }
    } else {
        emit_line("BLE_CHALLENGE|Nearby Host|5+0|std|white");
    }
}

static void send_packet(BridgeState *st, const char *payload) {
    size_t len = strlen(payload);
    if (len == 0 || len >= sizeof(st->last_notify_val)) return;
    if (st->hosting) {
        memcpy(st->last_notify_val, payload, len);
        st->last_notify_len = len;
        sd_bus_emit_properties_changed(st->bus, MOVE_CHAR_PATH, "org.bluez.GattCharacteristic1", "Value", NULL);
        return;
    }
    if (st->remote_move_char_path[0] != '\0') {
        sd_bus_message *m = NULL;
        if (sd_bus_message_new_method_call(st->bus, &m, BLUEZ_SERVICE, st->remote_move_char_path,
                                           "org.bluez.GattCharacteristic1", "WriteValue") >= 0) {
            sd_bus_message_append_array(m, 'y', payload, len);
            sd_bus_message_open_container(m, 'a', "{sv}");
            sd_bus_message_close_container(m);
            sd_bus_call(st->bus, m, 0, NULL, NULL);
            sd_bus_message_unref(m);
        }
    }
}

static int on_properties_changed(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)err;
    BridgeState *st = (BridgeState *)ud;
    const char *path = sd_bus_message_get_path(m);
    const char *iface = NULL;
    if (sd_bus_message_read(m, "s", &iface) < 0) return 0;

    if (st->remote_move_char_path[0] != '\0' && path && strcmp(path, st->remote_move_char_path) == 0 &&
        strcmp(iface, "org.bluez.GattCharacteristic1") == 0) {
        if (sd_bus_message_enter_container(m, 'a', "{sv}") > 0) {
            while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
                const char *k = NULL;
                if (sd_bus_message_read(m, "s", &k) < 0) break;
                if (strcmp(k, "Value") == 0) {
                    if (sd_bus_message_enter_container(m, 'v', "ay") > 0) {
                        const void *data = NULL;
                        size_t len = 0;
                        if (sd_bus_message_read_array(m, 'y', &data, &len) >= 0 && len > 0 && len < 512) {
                            char buf[512];
                            memcpy(buf, data, len);
                            buf[len] = '\0';
                            while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) buf[--len] = '\0';
                            if (len > 0) emit_line(buf);
                        }
                        sd_bus_message_exit_container(m);
                    }
                } else {
                    sd_bus_message_skip(m, "v");
                }
                sd_bus_message_exit_container(m);
            }
            sd_bus_message_exit_container(m);
        }
    } else if (st->connected_dev_path[0] != '\0' && path && strcmp(path, st->connected_dev_path) == 0 &&
               strcmp(iface, "org.bluez.Device1") == 0) {
        if (sd_bus_message_enter_container(m, 'a', "{sv}") > 0) {
            while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
                const char *k = NULL;
                if (sd_bus_message_read(m, "s", &k) < 0) break;
                if (strcmp(k, "Connected") == 0) {
                    int conn = 1;
                    if (sd_bus_message_read(m, "v", "b", &conn) >= 0 && !conn) {
                        emit_line("BLE_LINK_LOST|gatt_disc");
                    }
                } else {
                    sd_bus_message_skip(m, "v");
                }
                sd_bus_message_exit_container(m);
            }
            sd_bus_message_exit_container(m);
        }
    } else if (strcmp(iface, "org.bluez.Adapter1") == 0 &&
               (st->adapter_path[0] == '\0' || (path && strcmp(path, st->adapter_path) == 0))) {
        if (sd_bus_message_enter_container(m, 'a', "{sv}") > 0) {
            while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
                const char *k = NULL;
                if (sd_bus_message_read(m, "s", &k) < 0) break;
                if (strcmp(k, "Powered") == 0) {
                    int powered = 0;
                    if (sd_bus_message_read(m, "v", "b", &powered) >= 0) {
                        if (powered) {
                            emit_line("BLE_PREFLIGHT|READY");
                        } else {
                            bool had_link = st->peer_notifying || st->connected_dev_path[0] != '\0';
                            stop_all(st);
                            emit_line("BLE_PREFLIGHT|BT_OFF");
                            if (had_link) {
                                emit_line("BLE_LINK_LOST|bt_off");
                            }
                        }
                    }
                } else {
                    sd_bus_message_skip(m, "v");
                }
                sd_bus_message_exit_container(m);
            }
            sd_bus_message_exit_container(m);
        }
    } else if (st->scanning && strcmp(iface, "org.bluez.Device1") == 0) {
        scan_existing_peers(st);
    }
    return 0;
}

static int on_interfaces_added(sd_bus_message *m, void *ud, sd_bus_error *err) {
    (void)m; (void)err;
    BridgeState *st = (BridgeState *)ud;
    if (st->scanning) {
        scan_existing_peers(st);
    }
    return 0;
}

static void handle_command(BridgeState *st, char *line) {
    size_t n = strlen(line);
    while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
    if (n == 0) return;

    if (strcmp(line, "CHECK_PREFLIGHT") == 0) {
        emit_preflight(st);
    } else if (strcmp(line, "ENABLE_BT") == 0) {
        enable_bluetooth(st);
    } else if (strncmp(line, "HOST|", 5) == 0) {
        start_host(st, line + 5);
    } else if (strcmp(line, "SCAN") == 0) {
        start_scan(st);
    } else if (strncmp(line, "CONNECT|", 8) == 0) {
        long idx = strtol(line + 8, NULL, 10);
        if (idx >= 0) connect_peer(st, (size_t)idx);
    } else if (strncmp(line, "SEND|", 5) == 0) {
        send_packet(st, line + 5);
    } else if (strcmp(line, "STOP") == 0 || strcmp(line, "DISCONNECT") == 0) {
        stop_all(st);
    }
}

int main(void) {
    BridgeState st;
    memset(&st, 0, sizeof(st));

    int r = sd_bus_open_system(&st.bus);
    if (r < 0) {
        emit_line("BLE_PREFLIGHT|System D-Bus unavailable");
        return 1;
    }

    sd_bus_match_signal(st.bus, &st.slot_sig_props, BLUEZ_SERVICE, NULL,
                        "org.freedesktop.DBus.Properties", "PropertiesChanged",
                        on_properties_changed, &st);
    sd_bus_match_signal(st.bus, &st.slot_sig_ifaces, BLUEZ_SERVICE, "/",
                        "org.freedesktop.DBus.ObjectManager", "InterfacesAdded",
                        on_interfaces_added, &st);

    int bus_fd = sd_bus_get_fd(st.bus);
    char in_buf[1024];
    size_t in_len = 0;

    for (;;) {
        while (sd_bus_process(st.bus, NULL) > 0) {}
        struct pollfd fds[2];
        fds[0].fd = STDIN_FILENO;
        fds[0].events = POLLIN;
        fds[1].fd = bus_fd;
        fds[1].events = POLLIN;
        int pr = poll(fds, 2, 100);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (fds[0].revents & (POLLIN | POLLHUP)) {
            ssize_t nr = read(STDIN_FILENO, in_buf + in_len, sizeof(in_buf) - 1 - in_len);
            if (nr <= 0) break;
            in_len += (size_t)nr;
            in_buf[in_len] = '\0';
            char *nl = NULL;
            while ((nl = strchr(in_buf, '\n')) != NULL) {
                *nl = '\0';
                handle_command(&st, in_buf);
                size_t rem = in_len - (size_t)(nl - in_buf + 1);
                memmove(in_buf, nl + 1, rem);
                in_len = rem;
                in_buf[in_len] = '\0';
            }
            if (in_len >= sizeof(in_buf) - 1) in_len = 0;
        }
    }

    stop_all(&st);
    sd_bus_slot_unref(st.slot_sig_props);
    sd_bus_slot_unref(st.slot_sig_ifaces);
    sd_bus_unref(st.bus);
    return 0;
}
