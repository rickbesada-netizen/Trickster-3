package com.trickster.browser;

import android.content.Context;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/** Persistent profile catalogue. Runtime data isolation is tracked separately in capability status. */
public final class ProfileStore {
    private final File root;

    public ProfileStore(Context context) {
        root = new File(context.getFilesDir(), "trickster-profiles");
        if (!root.exists() && !root.mkdirs()) throw new IllegalStateException("Unable to create profile storage.");
        if (list().isEmpty()) create("Default");
    }

    public synchronized List<JSONObject> list() {
        List<JSONObject> profiles = new ArrayList<>();
        File[] dirs = root.listFiles(File::isDirectory);
        if (dirs == null) return profiles;
        for (File dir : dirs) {
            File file = new File(dir, "profile.json");
            if (!file.isFile()) continue;
            try { profiles.add(new JSONObject(Files.readString(file.toPath(), StandardCharsets.UTF_8))); }
            catch (Exception ignored) { }
        }
        return profiles;
    }

    public synchronized JSONObject create(String name) {
        String clean = name == null ? "" : name.trim();
        if (clean.isEmpty()) throw new IllegalArgumentException("Profile name cannot be empty.");
        JSONObject profile = new JSONObject();
        try {
            profile.put("schema_version", 2);
            profile.put("id", newId());
            profile.put("name", clean);
            profile.put("engine", "gecko");
            profile.put("created_at", System.currentTimeMillis());
            profile.put("settings", new JSONObject().put("accept_languages", "en-US,en")
                    .put("private_browsing", false).put("proxy", JSONObject.NULL));
            profile.put("fingerprint", new JSONObject().put("canvas_mode", "native")
                    .put("audio_mode", "native").put("webrtc_policy", "default"));
            profile.put("privacy", new JSONObject().put("block_trackers", true)
                    .put("block_third_party_cookies", true));
            write(profile);
            return profile;
        } catch (JSONException e) { throw new IllegalStateException("Could not create profile.", e); }
    }

    public synchronized JSONObject duplicate(String id) {
        JSONObject source = find(id);
        if (source == null) throw new IllegalArgumentException("Profile not found.");
        try {
            JSONObject copy = new JSONObject(source.toString());
            copy.put("id", newId());
            copy.put("name", source.optString("name", "Profile") + " copy");
            copy.put("created_at", System.currentTimeMillis());
            write(copy);
            return copy;
        } catch (JSONException e) { throw new IllegalStateException("Could not duplicate profile.", e); }
    }

    public synchronized void delete(String id) {
        if (list().size() <= 1) throw new IllegalStateException("Keep at least one profile.");
        deleteTree(new File(root, safeId(id)));
    }

    private JSONObject find(String id) {
        for (JSONObject item : list()) if (item.optString("id").equals(id)) return item;
        return null;
    }

    private void write(JSONObject profile) {
        File dir = new File(root, safeId(profile.optString("id")));
        if (!dir.exists() && !dir.mkdirs()) throw new IllegalStateException("Unable to create profile folder.");
        try {
            File target = new File(dir, "profile.json");
            File temp = new File(dir, "profile.json.tmp");
            Files.writeString(temp.toPath(), profile.toString(2), StandardCharsets.UTF_8);
            Files.move(temp.toPath(), target.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING,
                    java.nio.file.StandardCopyOption.ATOMIC_MOVE);
        } catch (Exception e) { throw new IllegalStateException("Unable to save profile.", e); }
    }

    private String newId() { return UUID.randomUUID().toString().replace("-", "").substring(0, 12); }
    private String safeId(String id) {
        if (id == null || !id.matches("[A-Za-z0-9_-]{1,80}")) throw new IllegalArgumentException("Invalid profile ID.");
        return id;
    }
    private void deleteTree(File file) {
        File[] children = file.listFiles();
        if (children != null) for (File child : children) deleteTree(child);
        if (file.exists() && !file.delete()) throw new IllegalStateException("Unable to delete profile data.");
    }
}
