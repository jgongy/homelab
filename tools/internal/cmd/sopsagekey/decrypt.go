package sopsagekey

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"

	"filippo.io/age"
	"filippo.io/age/armor"
)

// decryptKeysFile decrypts an ASCII-armored or binary scrypt-encrypted age key
// file completely in memory without spawning external CLI tools.
func decryptKeysFile(path string, passphrase []byte) ([]byte, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("reading %s: %w", path, err)
	}
	id, err := age.NewScryptIdentity(string(passphrase))
	if err != nil {
		return nil, fmt.Errorf("preparing scrypt identity: %w", err)
	}

	var src io.Reader = bytes.NewReader(raw)
	if bytes.HasPrefix(bytes.TrimSpace(raw), []byte(armor.Header)) {
		src = armor.NewReader(src)
	}
	decryptedReader, err := age.Decrypt(src, id)
	if err != nil {
		return nil, err
	}
	plaintext, err := io.ReadAll(decryptedReader)
	if err != nil {
		return nil, err
	}
	if !bytes.Contains(plaintext, []byte("AGE-SECRET-KEY-")) {
		clear(plaintext)
		return nil, errors.New("decrypted file does not contain an age secret key")
	}
	return plaintext, nil
}

// derivePublicKeys extracts recipient public keys from age identity bytes
// (supporting both post-quantum HybridIdentity and classic X25519Identity).
func derivePublicKeys(keyBytes []byte) ([]string, error) {
	identities, err := age.ParseIdentities(bytes.NewReader(keyBytes))
	if err != nil {
		return nil, fmt.Errorf("parsing age identities: %w", err)
	}
	var pubkeys []string
	for _, id := range identities {
		switch typed := id.(type) {
		case *age.HybridIdentity:
			pubkeys = append(pubkeys, typed.Recipient().String())
		case *age.X25519Identity:
			pubkeys = append(pubkeys, typed.Recipient().String())
		default:
			return nil, fmt.Errorf("unsupported age identity type %T", id)
		}
	}
	if len(pubkeys) == 0 {
		return nil, errors.New("no age identities found")
	}
	return pubkeys, nil
}
