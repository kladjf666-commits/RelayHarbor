import CryptoKit
import Foundation
import Security

private let service = "io.relayharbor.standalone.catalog"
private let account = "subscription-v1"
private let maximumSize = 32 * 1024 * 1024
private enum VaultFailure: Error { case key, input }

private func keychainKey(create: Bool) throws -> SymmetricKey {
    let identity: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: service,
        kSecAttrAccount as String: account
    ]
    var query = identity
    #if ISOLATED_KEYCHAIN
    // The test build must never search the user's login keychain or display UI.
    let path = FileManager.default.currentDirectoryPath + "/fixture.keychain-db"
    var isolated: SecKeychain?
    guard SecKeychainSetUserInteractionAllowed(false) == errSecSuccess else { throw VaultFailure.key }
    let password = "local-fixture"
    if create && !FileManager.default.fileExists(atPath: path) {
        guard SecKeychainCreate(path, UInt32(password.utf8.count), password, false, nil, &isolated) == errSecSuccess
            else { throw VaultFailure.key }
    } else {
        guard SecKeychainOpen(path, &isolated) == errSecSuccess else { throw VaultFailure.key }
    }
    guard let isolated,
          SecKeychainUnlock(isolated, UInt32(password.utf8.count), password, true) == errSecSuccess
        else { throw VaultFailure.key }
    if CommandLine.arguments.contains("--cleanup") {
        exit(SecKeychainDelete(isolated) == errSecSuccess ? 0 : 1)
    }
    query[kSecMatchSearchList as String] = [isolated]
    #endif
    query[kSecReturnData as String] = true
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    var found: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &found)
    if status == errSecSuccess, let bytes = found as? Data, bytes.count == 32 {
        return SymmetricKey(data: bytes)
    }
    guard status == errSecItemNotFound, create else { throw VaultFailure.key }
    let key = SymmetricKey(size: .bits256)
    var addition = identity
    #if ISOLATED_KEYCHAIN
    addition[kSecUseKeychain as String] = isolated
    #endif
    addition[kSecAttrLabel as String] = "RelayHarbor subscription storage key"
    addition[kSecValueData as String] = key.withUnsafeBytes { Data($0) }
    let added = SecItemAdd(addition as CFDictionary, nil)
    if added == errSecDuplicateItem { return try keychainKey(create: false) }
    guard added == errSecSuccess else { throw VaultFailure.key }
    return key
}

do {
    let args = CommandLine.arguments
    #if ISOLATED_KEYCHAIN
    if args.last == "--cleanup" { _ = try keychainKey(create: false) }
    #endif
    guard args.count == 2 || (args.count == 3 && args[2] == "--test-key") else {
        throw VaultFailure.input
    }
    let encrypt = args[1] == "seal"
    guard encrypt || args[1] == "open" else { throw VaultFailure.input }
    let input = FileHandle.standardInput
    let key: SymmetricKey
    if args.count == 3 {
        guard let bytes = try input.read(upToCount: 32), bytes.count == 32 else { throw VaultFailure.input }
        key = SymmetricKey(data: bytes)
    } else {
        key = try keychainKey(create: encrypt)
    }
    var body = Data()
    while let chunk = try input.read(upToCount: 65536), !chunk.isEmpty {
        body.append(chunk)
        guard body.count <= maximumSize else { throw VaultFailure.input }
    }
    let aad = Data(service.utf8)
    if encrypt {
        guard let sealed = try AES.GCM.seal(body, using: key, authenticating: aad).combined else {
            throw VaultFailure.input
        }
        try FileHandle.standardOutput.write(contentsOf: sealed)
    } else {
        let opened = try AES.GCM.open(AES.GCM.SealedBox(combined: body), using: key, authenticating: aad)
        try FileHandle.standardOutput.write(contentsOf: opened)
    }
} catch {
    exit(1)
}
