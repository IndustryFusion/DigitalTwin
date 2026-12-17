/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package org.industryfusion;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.TreeMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

import org.junit.Test;

/**
 * Opens the built CoreServices.jar, into which the shade plugin merges the
 * libraries: the notices and license texts of every one of them are in it,
 * unchanged (#1519; Apache License 2.0, section 4).
 */
public class ShadedJarIT {
    private static final String LICENSES = "META-INF/licenses/";
    private static final Pattern LEGAL = Pattern.compile("(META-INF/)?[^/]*(license|notice|copying)[^/]*", Pattern.CASE_INSENSITIVE);
    private static final Pattern NAME = Pattern.compile("(.+?)-\\d.*\\.jar");
    /** Apache-2.0 without a notice of their own, as their sources say: the text in META-INF/LICENSE covers them. */
    private static final List<String> APACHE_WITHOUT_NOTICE = Arrays.asList("error_prone_annotations", "j2objc-annotations", "jspecify");

    private static String text(final ZipFile jar, final String name) throws IOException {
        final ZipEntry entry = jar.getEntry(name);
        if (entry == null) {
            return "";
        }
        try (InputStream in = jar.getInputStream(entry)) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8).replace("\r", "");
        }
    }

    private static List<String> names(final ZipFile jar, final Pattern wanted) {
        final List<String> found = new ArrayList<>();
        for (final ZipEntry entry : Collections.list(jar.entries())) {
            if (!entry.isDirectory() && wanted.matcher(entry.getName()).matches()) {
                found.add(entry.getName());
            }
        }
        return found;
    }

    private static ZipFile shaded() throws IOException {
        return new ZipFile(System.getProperty("shaded.jar"));
    }

    /** {artifact: jar} of the libraries on the class path whose classes are in the shaded jar. */
    private static Map<String, File> merged(final ZipFile shaded) throws IOException {
        final Map<String, File> found = new TreeMap<>();
        final Pattern classes = Pattern.compile("(?!META-INF/|module-info).+\\.class");
        for (final String path : System.getProperty("java.class.path").split(File.pathSeparator)) {
            final File file = new File(path);
            final Matcher name = NAME.matcher(file.getName());
            if (file.isFile() && name.matches() && !file.equals(new File(shaded.getName()))) {
                try (ZipFile jar = new ZipFile(file)) {
                    final List<String> own = names(jar, classes);
                    if (!own.isEmpty() && own.stream().allMatch(one -> shaded.getEntry(one) != null)) {
                        found.put(name.group(1), file);
                    }
                }
            }
        }
        return found;
    }

    @Test
    public void everyMergedLibraryKeepsItsNoticesAndLicenses() throws IOException {
        final List<String> missing = new ArrayList<>();
        try (ZipFile shaded = shaded()) {
            final String license = text(shaded, "META-INF/LICENSE");
            final Map<String, File> merged = merged(shaded);
            for (final String known : Arrays.asList("flink-connector-kafka", "kafka-clients", "jackson-core", "jackson-databind",
                    "guava", "zstd-jni", "snappy-java", "lz4-java")) {
                assertTrue(known + " is among the merged libraries " + merged.keySet(), merged.containsKey(known));
            }
            for (final Map.Entry<String, File> library : merged.entrySet()) {
                try (ZipFile jar = new ZipFile(library.getValue())) {
                    final List<String> legal = names(jar, LEGAL);
                    for (final String name : legal) {
                        final String text = text(jar, name);
                        // a pointer to the Apache License 2.0 is replaced by the text it points to
                        final boolean pointer = text.length() < 1000 && text.contains("http://www.apache.org/licenses/LICENSE-2.0");
                        if (!text(shaded, name).contains(text.trim()) && !(name.toLowerCase(Locale.ROOT).contains("license") && pointer)) {
                            missing.add(library.getKey() + ": " + name);
                        }
                    }
                    if (legal.isEmpty() && !APACHE_WITHOUT_NOTICE.contains(library.getKey())
                            && text(shaded, LICENSES + library.getKey() + "/LICENSE").isEmpty()) {
                        missing.add(library.getKey() + ": it has no license file, and there is no " + LICENSES + library.getKey());
                    }
                }
            }
            assertTrue("the text of the Apache License 2.0", license.contains("Version 2.0, January 2004")
                    && license.contains("4. Redistribution.") && license.contains("END OF TERMS AND CONDITIONS"));
        }
        assertEquals("missing in the shaded jar", Collections.emptyList(), missing);
    }

    @Test
    public void theNoticesNameTheirProjects() throws IOException {
        try (ZipFile shaded = shaded()) {
            final String notice = text(shaded, "META-INF/NOTICE");
            for (final String wanted : Arrays.asList("Flink : Connectors : Kafka", "# Jackson JSON processor",
                    "Copyright 2007-, Tatu Saloranta", "Copyright 2018-2020 Raffaello Giulietti")) {
                assertTrue(wanted, notice.contains(wanted));
            }
            assertTrue("Kafka", text(shaded, "NOTICE").startsWith("Apache Kafka\nCopyright"));
            assertEquals("a jar that is shaded twice has every notice twice", 1, notice.split("Flink : Connectors : Kafka", -1).length - 1);
        }
    }

    @Test
    public void theNativeLibrariesHaveTheirLicenses() throws IOException {
        final String[][] texts = {
            {"zstd-jni/LICENSE", "Luben Karavelov"}, {"zstd-jni/LICENSE-zstd", "Copyright (c) Meta Platforms"},
            {"zstd-jni/LICENSE-divsufsort", "Yuta Mori"}, {"snappy-java/LICENSE", "Apache License"},
            {"snappy-java/NOTICE", "statically linked libstdc++"}, {"snappy-java/LICENSE-snappy", "Copyright 2011, Google Inc."},
            {"snappy-java/LICENSE-bitshuffle", "Kiyoshi Masui"}, {"lz4-java/LICENSE", "Apache License"},
            {"lz4-java/LICENSE-lz4", "Copyright (c) 2011-2020, Yann Collet"}, {"lz4-java/LICENSE-xxhash", "Copyright (C) 2012-2016, Yann Collet"}};
        try (ZipFile shaded = shaded()) {
            for (final String[] one : texts) {
                assertTrue(one[0], text(shaded, LICENSES + one[0]).contains(one[1]));
            }
        }
    }

    /** The texts are those of a version: a new one in pom.xml has to look at them again. */
    @Test
    public void theAddedTextsAreThoseOfTheMergedVersions() throws IOException {
        try (ZipFile shaded = shaded()) {
            final String readme = text(shaded, LICENSES + "README");
            final Map<String, File> merged = merged(shaded);
            for (final String library : Arrays.asList("zstd-jni", "snappy-java", "lz4-java")) {
                final String file = merged.get(library).getName();
                final String version = file.substring(library.length() + 1, file.length() - ".jar".length());
                assertTrue(library + " " + version + " in " + LICENSES + "README, with its texts",
                        readme.contains("\n" + library + " " + version + "\n"));
            }
        }
    }
}
